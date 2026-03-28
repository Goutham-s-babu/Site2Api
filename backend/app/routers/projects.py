from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from firebase_admin import firestore
from app.core.auth import get_current_user
from typing import List, Optional, Dict, Any

router = APIRouter(prefix="/projects", tags=["projects"])

class ProjectCreate(BaseModel):
    name: str
    siteUrl: str

class ApiConfigCreate(BaseModel):
    selectors: List[str]
    schema: Dict[str, Any]

def get_db():
    return firestore.client()

@router.post("/", summary="Create a new project")
def create_project(project: ProjectCreate, current_user: dict = Depends(get_current_user)):
    user_uid = current_user.get("uid")
    db = get_db()
    
    project_data = {
        "userId": user_uid,
        "name": project.name,
        "siteUrl": project.siteUrl,
        "createdAt": firestore.SERVER_TIMESTAMP
    }
    
    doc_ref = db.collection('projects').document()
    project_data["id"] = doc_ref.id
    doc_ref.set(project_data)
    
    return {"status": "success", "projectId": doc_ref.id, "name": project.name}

@router.get("/", summary="Get all projects for the current user")
def get_user_projects(current_user: dict = Depends(get_current_user)):
    user_uid = current_user.get("uid")
    db = get_db()
    
    projects_ref = db.collection('projects')
    # Using simple filtering by userId
    query = projects_ref.where('userId', '==', user_uid).order_by('createdAt', direction=firestore.Query.DESCENDING)
    
    results = []
    for doc in query.stream():
        data = doc.to_dict()
        if 'createdAt' in data and data['createdAt'] is not None:
            # Format timestamp to ISO string if possible
            if hasattr(data['createdAt'], 'isoformat'):
                data['createdAt'] = data['createdAt'].isoformat()
            else:
                data['createdAt'] = str(data['createdAt'])
        results.append(data)
        
    return {"projects": results}

@router.get("/{project_id}", summary="Get project details")
def get_project_details(project_id: str, current_user: dict = Depends(get_current_user)):
    user_uid = current_user.get("uid")
    db = get_db()
    
    doc_ref = db.collection('projects').document(project_id)
    doc = doc_ref.get()
    
    if not doc.exists:
        raise HTTPException(status_code=404, detail="Project not found")
        
    data = doc.to_dict()
    if data.get("userId") != user_uid:
        raise HTTPException(status_code=403, detail="Not authorized to access this project")
        
    if 'createdAt' in data and data['createdAt'] is not None:
        if hasattr(data['createdAt'], 'isoformat'):
            data['createdAt'] = data['createdAt'].isoformat()
        else:
            data['createdAt'] = str(data['createdAt'])
            
    return {"project": data}

@router.post("/{project_id}/api-configs", summary="Save API config for a project")
def save_api_config(project_id: str, config: ApiConfigCreate, current_user: dict = Depends(get_current_user)):
    user_uid = current_user.get("uid")
    db = get_db()
    
    # Verify ownership
    project_ref = db.collection('projects').document(project_id)
    project_doc = project_ref.get()
    
    if not project_doc.exists or project_doc.to_dict().get("userId") != user_uid:
        raise HTTPException(status_code=403, detail="Not authorized to modify this project")

    config_data = {
        "projectId": project_id,
        "userId": user_uid, # For easier security rules
        "selectors": config.selectors,
        "schema": config.schema,
        "createdAt": firestore.SERVER_TIMESTAMP
    }
    
    doc_ref = db.collection('api_configs').document()
    config_data["id"] = doc_ref.id
    doc_ref.set(config_data)
    
    return {"status": "success", "configId": doc_ref.id}

@router.post("/{project_id}/usage", summary="Increment API usage")
def increment_api_usage(project_id: str):
    # Depending on how the API is called, this might not require auth,
    # or it might use a special API key. Assuming it's an internal call for now.
    db = get_db()
    
    log_ref = db.collection('api_logs').document(project_id)
    try:
        log_ref.update({
            "requestCount": firestore.Increment(1),
            "lastUsed": firestore.SERVER_TIMESTAMP
        })
    except Exception:
        # Document might not exist yet
        log_ref.set({
            "id": project_id,
            "projectId": project_id,
            "requestCount": 1,
            "lastUsed": firestore.SERVER_TIMESTAMP
        })
        
    return {"status": "success"}

