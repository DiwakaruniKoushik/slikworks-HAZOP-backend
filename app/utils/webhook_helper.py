"""
Webhook Helper for Real-time Collaboration
Triggers WebSocket broadcasts via collaboration backend
"""

import logging
import httpx
from typing import Literal
from app.config import settings

logger = logging.getLogger(__name__)


async def trigger_hazop_update_webhook(
    project_id: str,
    user_email: str,
    update_type: Literal[
        "architecture",
        "functions", 
        "guidewords",
        "hazards",
        "mapping",
        "semantic_match"
    ]
):
    """
    Trigger webhook to broadcast HAZOP update to all users viewing the project
    
    Args:
        project_id: Project ID
        user_email: Email of user who made the change
        update_type: Type of update that occurred
    """
    if not settings.COLLABORATION_BACKEND_URL:
        logger.warning("COLLABORATION_BACKEND_URL not configured, skipping webhook")
        return
    
    try:
        webhook_url = f"{settings.COLLABORATION_BACKEND_URL}/api/v1/webhooks/hazop-updated"
        
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                webhook_url,
                json={
                    "projectId": project_id,
                    "updatedBy": user_email,
                    "updateType": update_type
                }
            )
            
            if response.status_code == 200:
                logger.info(
                    f"✅ Triggered HAZOP webhook: project={project_id}, "
                    f"type={update_type}, user={user_email}"
                )
            else:
                logger.warning(
                    f"⚠️ Webhook call failed with status {response.status_code}: "
                    f"{response.text}"
                )
                
    except httpx.TimeoutException:
        logger.error(f"❌ Webhook timeout for project {project_id}")
    except Exception as e:
        # Don't fail the HAZOP update if webhook fails
        logger.error(f"❌ Failed to trigger HAZOP webhook: {e}")