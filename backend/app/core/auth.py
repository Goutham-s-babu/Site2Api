import os
import firebase_admin
from firebase_admin import credentials, auth
from fastapi import HTTPException, Security, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.security.api_key import APIKeyHeader
from firebase_admin import firestore

# Ensure firebase-admin is initialized
if not len(firebase_admin._apps):
    try:
        # In a real environment, you might pass a serviceAccountKey.json path
        # Assuming the environment is set up such that application default credentials work
        # or we just initialize the default app
        firebase_admin.initialize_app()
    except Exception as e:
        print(f"Firebase Init Error: {e}")

security = HTTPBearer()

def get_current_user(credentials: HTTPAuthorizationCredentials = Security(security)):
    """
    Dependency to verify Firebase ID Token and return the decoded token containing the user's UID.
    """
    token = credentials.credentials
    try:
        decoded_token = auth.verify_id_token(token)
        return decoded_token
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid authentication credentials: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )


api_key_header = APIKeyHeader(name="Authorization", auto_error=False)

def verify_session_or_api_key(
    bearer: HTTPAuthorizationCredentials = Security(security),
    api_key_header_val: str = Security(api_key_header)
):
    """
    Validates either a Firebase JWT (Bearer token from frontend user)
    or a generated API key (Bearer sk_live_... from external script).
    Returns a dict with {"uid": str, "is_api_key": bool}
    """
    token = None
    if bearer:
        token = bearer.credentials
    elif api_key_header_val and api_key_header_val.startswith("Bearer "):
        token = api_key_header_val.split(" ")[1]
    
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required: Provide a Firebase JWT or an sk_live_ API Key via Authorization header.")
        
    if token.startswith("sk_live_"):
        # It's an API Key. Look it up in Firestore.
        db = firestore.client()
        docs = db.collection("api_keys").where("key", "==", token).limit(1).stream()
        key_doc = None
        for doc in docs:
            key_doc = doc
            break
            
        if not key_doc:
            raise HTTPException(status_code=401, detail="Invalid API Key")
            
        key_data = key_doc.to_dict()
        
        # Increment usage
        key_doc.reference.update({
            "usageCount": firestore.Increment(1),
            "lastUsed": firestore.SERVER_TIMESTAMP
        })
        
        return {"uid": key_data["userId"], "is_api_key": True}
        
    else:
        # It's a Firebase JWT
        try:
            decoded_token = auth.verify_id_token(token)
            return {"uid": decoded_token["uid"], "is_api_key": False}
        except Exception as e:
            raise HTTPException(status_code=401, detail=f"Invalid authentication credentials: {e}")

