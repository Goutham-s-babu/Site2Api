from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
import secrets
import string
from firebase_admin import firestore

from app.core.auth import get_current_user

router = APIRouter(prefix="/api/api-keys", tags=["API Keys"])

class APIKeyCreate(BaseModel):
    name: str

def generate_key_string() -> str:
    alphabet = string.ascii_letters + string.digits
    secret = ''.join(secrets.choice(alphabet) for _ in range(32))
    return f"sk_live_{secret}"

@router.post("/", summary="Generate a new API Key")
def create_api_key(body: APIKeyCreate, current_user: dict = Depends(get_current_user)):
    user_uid = current_user.get("uid")
    db = firestore.client()
    
    key_string = generate_key_string()
    
    key_data = {
        "userId": user_uid,
        "name": body.name,
        "key": key_string,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "lastUsed": None,
        "usageCount": 0
    }
    
    doc_ref = db.collection('api_keys').document()
    key_data["id"] = doc_ref.id
    doc_ref.set(key_data)
    
    return {
        "id": doc_ref.id,
        "name": body.name,
        "key": key_string,  # Only returned once!
        "createdAt": "Just now",
        "usageCount": 0
    }

@router.get("/", summary="List all API keys for user")
def list_api_keys(current_user: dict = Depends(get_current_user)):
    user_uid = current_user.get("uid")
    db = firestore.client()
    
    query = db.collection('api_keys').where('userId', '==', user_uid).order_by('createdAt', direction=firestore.Query.DESCENDING)
    results = []
    
    for doc in query.stream():
        data = doc.to_dict()
        # Obfuscate the key for listing!
        full_key = data.get("key", "")
        if full_key.startswith("sk_live_") and len(full_key) > 12:
            data["key"] = f"sk_live_...{full_key[-4:]}"
            
        if 'createdAt' in data and data['createdAt'] is not None:
            if hasattr(data['createdAt'], 'isoformat'):
                data['createdAt'] = data['createdAt'].isoformat()
            else:
                data['createdAt'] = str(data['createdAt'])
        if 'lastUsed' in data and data['lastUsed'] is not None:
            if hasattr(data['lastUsed'], 'isoformat'):
                data['lastUsed'] = data['lastUsed'].isoformat()
            else:
                data['lastUsed'] = str(data['lastUsed'])       
                
        results.append(data)
        
    return {"api_keys": results}
    
@router.delete("/{key_id}", summary="Revoke an API key")
def revoke_api_key(key_id: str, current_user: dict = Depends(get_current_user)):
    user_uid = current_user.get("uid")
    db = firestore.client()
    
    doc_ref = db.collection('api_keys').document(key_id)
    doc = doc_ref.get()
    
    if not doc.exists or doc.to_dict().get("userId") != user_uid:
        raise HTTPException(status_code=403, detail="Not authorized")
        
    doc_ref.delete()
    return {"status": "revoked", "id": key_id}
