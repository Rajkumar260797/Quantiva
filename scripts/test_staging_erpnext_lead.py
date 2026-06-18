import argparse
import asyncio

from dotenv import load_dotenv


async def main():
    parser = argparse.ArgumentParser(description="Create/find a test Lead in the staging ERPNext site.")
    parser.add_argument("--env-file", default=".env.staging")
    parser.add_argument("--phone", required=True)
    parser.add_argument("--name", default="Staging Test Lead")
    parser.add_argument("--product", default="Rocotile")
    parser.add_argument("--sales-person", default="")
    args = parser.parse_args()

    load_dotenv(args.env_file, override=True)

    from app.config import settings
    from app.api.webhooks import _default_sales_person_for_product
    from app.services.erpnext_service import ERPNextService

    sales_person = args.sales_person or _default_sales_person_for_product(args.product)
    service = ERPNextService(
        settings.ERPNEXT_URL,
        settings.ERPNEXT_API_KEY,
        settings.ERPNEXT_API_SECRET,
    )
    lead = await service.create_lead(
        name=args.name,
        phone=args.phone,
        source="Staging Test",
        product_enquired=args.product,
        customer_category="B2C",
        sales_person=sales_person,
    )

    if not lead:
        raise SystemExit("Lead create/find failed. Check ERPNext response above.")

    print("STAGING_LEAD_OK")
    print("Lead:", lead.get("name"))
    print("Product:", lead.get("custom_product_enquired"))
    print("Sales Person:", lead.get("custom_sales_person"))


if __name__ == "__main__":
    asyncio.run(main())
