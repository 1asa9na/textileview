import os
import uvicorn
import firebase_admin
import pyrebase
import json
import base64
from dotenv import load_dotenv
from pydantic import BaseModel
from typing import Union

import logging
import sys

from fastapi import FastAPI, Request, File, UploadFile, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import HTTPException
from fastapi.security import OAuth2PasswordBearer
from firebase_admin import credentials, auth
from celery_worker import predict_breathability, predict_textile_classification, predict_drape_rigidity

app = FastAPI()
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)
stream_handler = logging.StreamHandler(sys.stdout)
log_formatter = logging.Formatter("%(asctime)s [%(processName)s: %(process)d] [%(threadName)s: %(thread)d] [%(levelname)s] %(name)s: %(message)s")
stream_handler.setFormatter(log_formatter)
logger.addHandler(stream_handler)

logger.info('API is starting up')

load_dotenv()

d = {
  "type": os.getenv("TYPE"),
  "project_id": os.getenv("PROJECT_ID"),
  "private_key_id": os.getenv("PRIVATE_KEY_ID"),
  "private_key":os.getenv("PRIVATE_KEY"),
  "client_email": os.getenv("client_email"),
  "client_id": os.getenv("client_id"),
  "auth_uri": os.getenv("auth_uri"),
  "token_uri": os.getenv("token_uri"),
  "auth_provider_x509_cert_url": os.getenv("auth_provider_x509_cert_url"),
  "client_x509_cert_url": os.getenv("client_x509_cert_url"),
  "universe_domain": os.getenv("universe_domain")
}

cred = credentials.Certificate(d)
firebase = firebase_admin.initialize_app(cred)
pb = pyrebase.initialize_app(json.load(open('firebase_config.json')))
allow_all = ['*']
app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_all,
    allow_credentials=True,
    allow_methods=allow_all,
    allow_headers=allow_all,
)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl='token')

class Parameter(BaseModel):
    parameter: str
    value: Union[str, bytes]

class RequestData(BaseModel):
    parameters: list[Parameter]

@app.post("/signup", include_in_schema=False)
async def signup(request: Request):
    req = await request.json()
    if 'email' not in req or 'password' not in req:
        return HTTPException(status_code=400, detail={'message': 'Error! Missing Email or Password'})
    email = req['email']
    password = req['password']
    if email is None or password is None:
        return HTTPException(status_code=400, detail={'message': 'Error! Missing Email or Password'})
    try:
        user = auth.create_user(
            email=email,
            password=password
        )
        return JSONResponse(content={'message': f'Successfully created user {user.uid}'}, status_code=200)
    except:
        return HTTPException(status_code=400, detail={'message': 'Error Creating User'})


@app.post("/login", include_in_schema=False)
async def login(request: Request):
    req_json = await request.json()
    email = req_json['email']
    password = req_json['password']
    try:
        user = pb.auth().sign_in_with_email_and_password(email, password)
        token = user['idToken']
        return JSONResponse(content={'token': token}, status_code=200)
    except:
        return HTTPException(detail={'message': 'There was an error logging in'}, status_code=400)

async def verify_token(token: str = Depends(oauth2_scheme)):
    try:
        return auth.verify_id_token(token)
    except:
        raise HTTPException(status_code=401, detail='Invalid token')


@app.post("/predict-breathability")
async def predict_breathability_method(request: Request, user_data: str = Depends(verify_token)):
    json = await request.json()
    opened_img = base64.b64decode(json['img'])
    
    breathability_result = predict_breathability.delay(opened_img).get()

    body = {
        'option': 'breath',
        'option_response': [
            {
                'name': 'Воздухопроницаемость', 
                'option': 'breath',
                'result': breathability_result
            }
        ]
    }

    return JSONResponse(content=body, status_code=200)


@app.post("/predict-textile-classification")
async def predict_textile_classification_method(request: Request, user_data: str = Depends(verify_token)):
    json = await request.json()
    opened_img = base64.b64decode(json['img'])
    
    textile_classification_result = predict_textile_classification.delay(opened_img).get()

    body = {
        'option': 'type',
        'option_response': [
            {
                'name': 'Тип материала', 
                'option': 'type',
                'result': textile_classification_result
            }
        ]
    }

    return JSONResponse(content=body, status_code=200)


@app.post("/predict-drape-rigidity")
async def predict_drape_rigidity_method(request: Request, user_data: str = Depends(verify_token)):
    json = await request.json()
    
    prediction = predict_drape_rigidity.delay([json['Height'], json['Density'], json['Consist'], 
                                 json['Thread'], json['is_fabric'], json['is_knitwear']]).get()

    body = {
        'option': 'stiffdrape',
        'option_response': [
            {
                'name': 'Драпируемость', 
                'option': 'drape',
                'result': prediction[0]
            },
            {
                'name': 'Жесткость', 
                'option': 'rigidity',
                'result': prediction[1]
            }
        ]
    }

    return JSONResponse(content=body, status_code=200)

if __name__ == "__main__":
    uvicorn.run("main:app")