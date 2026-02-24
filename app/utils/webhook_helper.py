"""
Webhook Helper for Real-time Collaboration
Triggers WebSocket broadcasts via collaboration backend
"""

import logging
import httpx
from typing import Literal, Optional, Dict, Any
from app.config import settings

logger = logging.getLogger(__name__)

async def trigger_hazop_update_webhook(
    project_id: str,
    user_email: str,
    update_type: Literal[
        "architecture",
        "data_setup",
        "worksheet",
        "general"
    ],
    hazop_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None
):
    """Trigger webhook to broadcast HAZOP update"""
    
    print(f"🔵 trigger_hazop_update_webhook CALLED:")
    print(f"  - project_id: {project_id}")
    print(f"  - user_email: {user_email}")
    print(f"  - update_type: {update_type}")
    print(f"  - hazop_id: {hazop_id}")
    if metadata:
        print(f"   - metadata: {metadata}")
    
    if not settings.COLLABORATION_BACKEND_URL:
        print("❌ COLLABORATION_BACKEND_URL not configured!")
        logger.warning("COLLABORATION_BACKEND_URL not configured, skipping webhook")
        return
    
    try:
        # ✅ CORRECT URL - matches collaboration backend route
        webhook_url = f"{settings.COLLABORATION_BACKEND_URL}/api/v1/webhooks/hazop-updated"
        print(f"📤 Sending webhook to: {webhook_url}")
        
        payload = {
            "projectId": project_id,
            "updatedBy": user_email,
            "updateType": update_type,
            "hazopId": hazop_id,
            **(metadata or {})
        }
        
        print(f"📦 Payload: {payload}")
        
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(webhook_url, json=payload)
            
            print(f"📨 Response status: {response.status_code}")
            print(f"📨 Response body: {response.text}")
            
            if response.status_code == 200:
                logger.info(
                    f"✅ Triggered HAZOP webhook: project={project_id}, "
                    f"hazop={hazop_id}, type={update_type}, user={user_email}"
                )
                print("✅ Webhook sent successfully!")
            else:
                logger.warning(
                    f"⚠️ Webhook call failed with status {response.status_code}: "
                    f"{response.text}"
                )
                print(f"⚠️ Webhook failed: {response.status_code}")
                
    except httpx.ConnectError as e:
        print(f"❌ Cannot connect to collaboration backend: {e}")
        logger.error(f"❌ Connection error: {e}")
    except httpx.TimeoutException:
        print(f"❌ Webhook timeout!")
        logger.error(f"❌ Webhook timeout for project {project_id}")
    except Exception as e:
        print(f"❌ Webhook exception: {e}")
        logger.error(f"❌ Failed to trigger HAZOP webhook: {e}")