import csv
from datetime import datetime
from pathlib import Path

from database import Base, SessionLocal, engine
from models import ImportRun, Price, PriceHistory, Product, Shop


CSV_FILE = "supermarket_prices.csv"


def text_to_bool(value):
    return str(value).strip().lower() in {"true", "1", "yes", "available"}


def _optional_float(value):
    value = str(value or "").strip()
    return float(value) if value else None


def get_or_create_shop(db, row):
    shop_name = row["shop_name"].strip()
    city = row["city"].strip()
    shop = db.query(Shop).filter(Shop.name == shop_name, Shop.city == city).first()
    if shop:
        shop.shop_type = row.get("shop_type", "supermarket").strip() or "supermarket"
        shop.latitude = _optional_float(row.get("latitude"))
        shop.longitude = _optional_float(row.get("longitude"))
        return shop

    shop = Shop(
        name=shop_name,
        shop_type=row.get("shop_type", "supermarket").strip() or "supermarket",
        city=city,
        latitude=_optional_float(row.get("latitude")),
        longitude=_optional_float(row.get("longitude")),
    )
    db.add(shop)
    db.flush()
    return shop


def get_or_create_product(db, row):
    product_name = row["product_name"].strip()
    product = db.query(Product).filter(Product.name == product_name).first()
    if product:
        return product
    product = Product(
        name=product_name,
        category=row.get("category", "Other").strip() or "Other",
        unit=row.get("unit", "unit").strip() or "unit",
    )
    db.add(product)
    db.flush()
    return product


def update_or_create_price(db, shop, product, row, source):
    price = db.query(Price).filter(Price.shop_id == shop.id, Price.product_id == product.id).first()
    new_price = float(row["price_per_unit"])
    availability = text_to_bool(row.get("available", "true"))
    old_price = price.price_per_unit if price else None

    if price:
        price.price_per_unit = new_price
        price.available = availability
        price.source = source
        price.updated_at = datetime.utcnow()
        action = "updated"
    else:
        price = Price(
            shop_id=shop.id,
            product_id=product.id,
            price_per_unit=new_price,
            available=availability,
            source=source,
            updated_at=datetime.utcnow(),
        )
        db.add(price)
        db.flush()
        action = "created"

    db.add(PriceHistory(
        price_id=price.id,
        shop_id=shop.id,
        product_id=product.id,
        old_price=old_price,
        new_price=new_price,
        source=source,
    ))
    return action


def import_price_csv(csv_path, source="scraper_bot", db=None):
    Base.metadata.create_all(bind=engine)
    owns_session = db is None
    db = db or SessionLocal()
    path = Path(csv_path)
    run = ImportRun(
        filename=path.name,
        source_name=source,
        status="running",
    )
    db.add(run)
    db.flush()
    errors = []

    try:
        with path.open(mode="r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            required = {"shop_name", "city", "product_name", "price_per_unit"}
            missing = required.difference(reader.fieldnames or [])
            if missing:
                raise ValueError(f"Missing CSV columns: {', '.join(sorted(missing))}")

            for row_number, row in enumerate(reader, start=2):
                run.rows_seen += 1
                try:
                    shop = get_or_create_shop(db, row)
                    product = get_or_create_product(db, row)
                    action = update_or_create_price(db, shop, product, row, source)
                    if action == "updated":
                        run.prices_updated += 1
                    else:
                        run.prices_created += 1
                except Exception as error:
                    errors.append(f"Row {row_number}: {error}")

        run.status = "completed_with_warnings" if errors else "completed"
        run.errors = "\n".join(errors) or None
        db.commit()
        db.refresh(run)
        return {
            "id": run.id,
            "filename": run.filename,
            "status": run.status,
            "rows_seen": run.rows_seen,
            "prices_created": run.prices_created,
            "prices_updated": run.prices_updated,
            "errors": errors,
        }
    except Exception as error:
        db.rollback()
        failed_run = ImportRun(
            filename=path.name,
            source_name=source,
            status="failed",
            errors=str(error),
        )
        db.add(failed_run)
        db.commit()
        raise
    finally:
        if owns_session:
            db.close()


def run_morning_price_bot():
    result = import_price_csv(CSV_FILE, source="website_bot")
    print(
        f"Price bot completed: {result['prices_created']} created, "
        f"{result['prices_updated']} updated."
    )


if __name__ == "__main__":
    run_morning_price_bot()
