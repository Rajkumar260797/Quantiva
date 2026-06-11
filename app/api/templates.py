
"""Template Management API"""



from fastapi import APIRouter, HTTPException

import logging

from app.services.wati_template_manager import get_template_manager

from app.prompts.wati_templates import PROFESSIONAL_TEMPLATES, TEMPLATE_VARIABLES



logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/templates", tags=["templates"])





@router.post("/create-all")

async def create_all_templates():

    """Create ALL Bioman templates"""

    try:

        template_manager = get_template_manager()

        result = await template_manager.create_all_templates()

        return result

    

    except Exception as e:

        logger.error(f"Error: {str(e)}")

        raise HTTPException(status_code=500, detail=str(e))





@router.post("/create/{template_key}")

async def create_single_template(template_key: str):

    """Create a single template"""

    try:

        if template_key not in PROFESSIONAL_TEMPLATES:

            raise HTTPException(status_code=400, detail=f"Template '{template_key}' not found")

        

        template_data = PROFESSIONAL_TEMPLATES[template_key]

        template_manager = get_template_manager()

        result = await template_manager.create_template(template_key, template_data)

        

        return result

    

    except Exception as e:

        logger.error(f"Error: {str(e)}")

        raise HTTPException(status_code=500, detail=str(e))





@router.get("/local/all")

async def get_local_templates():

    """Get all local templates"""

    try:

        templates = []

        

        for key, template in PROFESSIONAL_TEMPLATES.items():

            templates.append({

                "key": key,

                "name": template.get("name"),

                "category": template.get("category"),

                "preview": template.get("body", "")[:100] + "..."

            })

        

        return {

            "status": "success",

            "total_templates": len(templates),

            "templates": templates

        }

    

    except Exception as e:

        logger.error(f"Error: {str(e)}")

        raise HTTPException(status_code=500, detail=str(e))





@router.get("/local/{template_key}")

async def get_local_template(template_key: str):

    """Get details of a specific local template"""

    try:

        if template_key not in PROFESSIONAL_TEMPLATES:

            raise HTTPException(status_code=404, detail="Template not found")

        

        template = PROFESSIONAL_TEMPLATES[template_key]

        variables = TEMPLATE_VARIABLES.get(template_key, [])

        

        return {

            "status": "success",

            "template": {

                "key": template_key,

                "name": template.get("name"),

                "category": template.get("category"),

                "header_text": template.get("header_text"),

                "body": template.get("body"),

                "footer": template.get("footer"),

                "variables_needed": variables

            }

        }

    

    except Exception as e:

        logger.error(f"Error: {str(e)}")

        raise HTTPException(status_code=500, detail=str(e))

