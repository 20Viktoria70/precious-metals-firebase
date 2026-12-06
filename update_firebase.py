
# ============================================================
# ЛАБОРАТОРНА РОБОТА №3
# Автоматичне оновлення цін дорогоцінних металів у Firebase
# ============================================================

import os
import re
import json
import requests
import pandas as pd
import yfinance as yf
import firebase_admin

from io import BytesIO
from datetime import date, timedelta
from pypdf import PdfReader
from firebase_admin import credentials, db


# ============================================================
# 1. НАЛАШТУВАННЯ FIREBASE
# ============================================================

DATABASE_URL = os.environ["FIREBASE_DATABASE_URL"]
credentials_json = os.environ["FIREBASE_CREDENTIALS_JSON"]

credentials_dict = json.loads(credentials_json)
cred = credentials.Certificate(credentials_dict)

if not firebase_admin._apps:
    firebase_admin.initialize_app(
        cred,
        {"databaseURL": DATABASE_URL}
    )

historical_ref = db.reference("historical_prices")
current_ref = db.reference("current_prices")
metadata_ref = db.reference("metadata")


# ============================================================
# 2. НАЛАШТУВАННЯ ПЕРІОДУ ЗАВАНТАЖЕННЯ
# ============================================================

end_date = date.today()
start_date = end_date - timedelta(days=30)

print(
    f"Період завантаження: "
    f"{start_date} - {end_date}"
)


# ============================================================
# 3. НАЛАШТУВАННЯ ДЖЕРЕЛ ДАНИХ
# ============================================================

KITCO_API = "https://www.kitco.com/api/proxy-historical-data"

UMICORE_PDF_URL = (
    "https://pmm.umicore.com/api/chart/export/pdf/"
)

UMICORE_METALS = {
    "Platinum": "PT",
    "Palladium": "PD",
    "Rhodium": "RH",
    "Iridium": "IR",
    "Ruthenium": "RU"
}

KITCO_METALS = {
    "AU": "Gold_Kitco",
    "AG": "Silver_Kitco",
    "PT": "Platinum_Kitco",
    "PD": "Palladium_Kitco"
}

INDICATORS = [
    "Gold",
    "Silver",
    "Platinum",
    "Palladium",
    "Rhodium",
    "Iridium",
    "Ruthenium",
    "SP500",
    "FTSE100"
]


# ============================================================
# 4. ДОПОМІЖНА ФУНКЦІЯ ДЛЯ ЧИСЛОВИХ ЗНАЧЕНЬ
# ============================================================

def to_number(value):

    if isinstance(value, dict):
        value = value.get("USD")

    if value is None:
        return None

    return pd.to_numeric(
        str(value).replace(",", "").replace("$", "").strip(),
        errors="coerce"
    )


# ============================================================
# 5. ЗАВАНТАЖЕННЯ ДАНИХ UMICORE
# ============================================================

def download_umicore_metals(start_date, end_date):

    print("Завантаження даних Umicore...")

    records = []

    for metal, code in UMICORE_METALS.items():

        print(f"Завантаження {metal}...")

        url = (
            f"{UMICORE_PDF_URL}"
            f"{code}/"
            f"{start_date.isoformat()}/"
            f"{end_date.isoformat()}/"
            f"AMUS/"
        )

        response = requests.get(
            url,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "application/pdf"
            },
            timeout=60
        )

        response.raise_for_status()

        if not response.content.startswith(b"%PDF"):
            raise ValueError(
                f"Umicore не повернув PDF для {metal}."
            )

        reader = PdfReader(BytesIO(response.content))

        pdf_text = "\n".join(
            page.extract_text() or ""
            for page in reader.pages
        )

        # Знаходимо дати та відповідні ціни у PDF.
        matches = re.findall(
            r"(\d{4}-\d{2}-\d{2})\s+([\d,]+\.\d+)",
            pdf_text
        )

        if not matches:
            print(
                f"ПОПЕРЕДЖЕННЯ: "
                f"не знайдено цін для {metal}."
            )
            continue

        metal_records = 0

        for date_text, price_text in matches:

            price_date = pd.to_datetime(
                date_text,
                errors="coerce"
            )

            price = to_number(price_text)

            if pd.isna(price_date) or pd.isna(price):
                continue

            if not (
                pd.Timestamp(start_date)
                <= price_date
                <= pd.Timestamp(end_date)
            ):
                continue

            records.append({
                "Date": price_date,
                f"{metal}_Umicore": float(price)
            })

            metal_records += 1

        print(
            f"{metal}: "
            f"{metal_records} записів"
        )

    df = pd.DataFrame(records)

    if df.empty:
        raise ValueError(
            "Umicore не повернув історичних цін."
        )

    # Об'єднуємо записи різних металів за датою.
    df = (
        df.groupby("Date", as_index=False)
        .first()
        .sort_values("Date")
        .reset_index(drop=True)
    )

    print(
        "Umicore:",
        len(df),
        "дат"
    )

    return df


# ============================================================
# 6. ЗАВАНТАЖЕННЯ ДАНИХ KITCO
# ============================================================

def download_kitco(start_date, end_date):

    print("Завантаження даних Kitco...")

    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)

    records = []

    for year in range(start.year, end.year + 1):

        response = requests.get(
            KITCO_API,
            params={"year": year},
            headers={
                "User-Agent": "Mozilla/5.0"
            },
            timeout=60
        )

        response.raise_for_status()

        year_data = response.json()

        if not isinstance(year_data, dict):
            raise ValueError(
                "Невідомий формат відповіді Kitco."
            )

        raw_data = year_data.get("data", [])

        if isinstance(raw_data, str):
            raw_data = json.loads(raw_data)

        if isinstance(raw_data, dict):

            data_items = []

            for key, value in raw_data.items():

                if isinstance(value, dict):
                    day_info = value.copy()
                    day_info.setdefault("date", key)
                    data_items.append(day_info)

        elif isinstance(raw_data, list):
            data_items = raw_data

        else:
            raise ValueError(
                "Невідомий формат даних Kitco."
            )

        for day_info in data_items:

            if not isinstance(day_info, dict):
                continue

            day = pd.to_datetime(
                day_info.get(
                    "date",
                    day_info.get("Date")
                ),
                errors="coerce"
            )

            if pd.isna(day):
                continue

            if day < start or day > end:
                continue

            hubs = day_info.get("hubs", {})

            if not isinstance(hubs, dict):
                continue

            hub_data = hubs.get("London", {})

            if not isinstance(hub_data, dict):
                continue

            row = {"Date": day}

            for code, column in KITCO_METALS.items():

                row[column] = to_number(
                    hub_data.get(code)
                )

            records.append(row)

    df = pd.DataFrame(records)

    if df.empty:
        raise ValueError(
            "Kitco не повернув даних за вибраний період."
        )

    df = (
        df.drop_duplicates(subset=["Date"], keep="last")
        .sort_values("Date")
        .reset_index(drop=True)
    )

    print("Kitco:", len(df), "записів")

    return df


# ============================================================
# 7. ЗАВАНТАЖЕННЯ ДАНИХ YAHOO FINANCE
# ============================================================

def download_yahoo(tickers, start_date, end_date, source_name):

    print(f"Завантаження даних {source_name}...")

    result = []

    for ticker, column in tickers.items():

        data = yf.download(
            ticker,
            start=start_date,
            end=end_date + timedelta(days=1),
            progress=False,
            auto_adjust=False
        )

        if data.empty:
            print("Немає даних для", ticker)
            continue

        close = data["Close"]

        if isinstance(close, pd.DataFrame):
            close = close.iloc[:, 0]

        temp = close.reset_index()
        temp.columns = ["Date", column]

        temp["Date"] = pd.to_datetime(
            temp["Date"],
            errors="coerce"
        ).dt.tz_localize(None)

        temp[column] = pd.to_numeric(
            temp[column],
            errors="coerce"
        )

        result.append(temp)

    if not result:
        raise ValueError(
            f"{source_name} не повернув даних."
        )

    df = result[0]

    for temp in result[1:]:

        df = df.merge(
            temp,
            on="Date",
            how="outer"
        )

    print(
        f"{source_name}:",
        len(df),
        "записів"
    )

    return df


# ============================================================
# 8. ЗАВАНТАЖЕННЯ ДАНИХ З УСІХ ДЖЕРЕЛ
# ============================================================

print("\nПочаток завантаження даних...\n")

source_frames = []
successful_sources = []

# Umicore — п'ять металів платинової групи.

try:

    df_umicore = download_umicore_metals(
        start_date,
        end_date
    )

    source_frames.append(df_umicore)
    successful_sources.append("Umicore")

except Exception as error:

    print("ПОПЕРЕДЖЕННЯ: Umicore недоступний.")
    print("Причина:", error)


# Kitco — золото та срібло.

try:

    df_kitco = download_kitco(
        start_date,
        end_date
    )

    source_frames.append(df_kitco)
    successful_sources.append("Kitco")

except Exception as error:

    print("ПОПЕРЕДЖЕННЯ: Kitco недоступний.")
    print("Причина:", error)


# Yahoo Finance — золото та срібло.

try:

    df_yahoo_metals = download_yahoo(
        {
            "GC=F": "Gold_Yahoo",
            "SI=F": "Silver_Yahoo"
        },
        start_date,
        end_date,
        "Yahoo Finance Metals"
    )

    source_frames.append(df_yahoo_metals)
    successful_sources.append("Yahoo Finance Metals")

except Exception as error:

    print(
        "ПОПЕРЕДЖЕННЯ: "
        "Yahoo Finance (метали) недоступний."
    )
    print("Причина:", error)


# Yahoo Finance — економічні індекси.

try:

    df_indices = download_yahoo(
        {
            "^GSPC": "SP500",
            "^FTSE": "FTSE100"
        },
        start_date,
        end_date,
        "Yahoo Finance Indices"
    )

    source_frames.append(df_indices)
    successful_sources.append("Yahoo Finance Indices")

except Exception as error:

    print(
        "ПОПЕРЕДЖЕННЯ: "
        "економічні індекси недоступні."
    )
    print("Причина:", error)


if not source_frames:
    raise RuntimeError(
        "Не вдалося завантажити дані "
        "з жодного джерела."
    )


# ============================================================
# 9. ОБ'ЄДНАННЯ ДАНИХ
# ============================================================

df_all = source_frames[0].copy()

for frame in source_frames[1:]:

    df_all = df_all.merge(
        frame,
        on="Date",
        how="outer"
    )

df_all["Date"] = pd.to_datetime(
    df_all["Date"],
    errors="coerce"
)

df_all = (
    df_all.dropna(subset=["Date"])
    .sort_values("Date")
    .reset_index(drop=True)
)


# ============================================================
# 10. ФОРМУВАННЯ ЄДИНОЇ ТАБЛИЦІ ПОКАЗНИКІВ
# ============================================================

def get_column(df, name):

    if name in df.columns:
        return pd.to_numeric(
            df[name],
            errors="coerce"
        )

    return pd.Series(
        index=df.index,
        dtype="float64"
    )


# Золото: Kitco, резервне джерело — Yahoo Finance.

df_all["Gold"] = get_column(
    df_all, "Gold_Kitco"
).combine_first(
    get_column(df_all, "Gold_Yahoo")
)


# Срібло: Kitco, резервне джерело — Yahoo Finance.

df_all["Silver"] = get_column(
    df_all, "Silver_Kitco"
).combine_first(
    get_column(df_all, "Silver_Yahoo")
)


# Платина та паладій: Umicore, резервне джерело — Kitco.

for metal in ["Platinum", "Palladium"]:

    df_all[metal] = get_column(
        df_all, f"{metal}_Umicore"
    ).combine_first(
        get_column(df_all, f"{metal}_Kitco")
    )


# Родій, іридій та рутеній: Umicore.

for metal in ["Rhodium", "Iridium", "Ruthenium"]:

    df_all[metal] = get_column(
        df_all, f"{metal}_Umicore"
    )


# Перевірка наявності всіх показників.

for indicator in INDICATORS:

    if indicator not in df_all.columns:
        df_all[indicator] = pd.NA


df_final = df_all[
    ["Date"] + INDICATORS
].copy()

df_final["Date"] = df_final["Date"].dt.strftime(
    "%Y-%m-%d"
)

print("\nОб'єднані дані:")
print(df_final.tail(10))

print(
    "\nКількість завантажених записів:",
    len(df_final)
)


# ============================================================
# 11. ОНОВЛЕННЯ ІСТОРИЧНИХ ДАНИХ FIREBASE
# ============================================================

print("\nОновлення історичних даних Firebase...")

updated_records = 0

for _, row in df_final.iterrows():

    daily_data = {}

    for indicator in INDICATORS:

        value = row[indicator]

        if pd.notna(value):
            daily_data[indicator] = float(value)

    if daily_data:

        date_key = row["Date"]

        historical_ref.child(date_key).update(
            daily_data
        )

        updated_records += 1

print("Оновлено дат:", updated_records)


# ============================================================
# 12. ОНОВЛЕННЯ ПОТОЧНИХ ЦІН
# ============================================================

print("\nОновлення поточних цін...")

current_data = current_ref.get() or {}

for indicator in INDICATORS:

    available_data = df_final.dropna(
        subset=[indicator]
    )

    if not available_data.empty:

        last_row = available_data.iloc[-1]

        current_data[indicator] = {
            "date": last_row["Date"],
            "value": float(last_row[indicator])
        }

current_ref.update(current_data)

print("Поточні ціни оновлено.")


# ============================================================
# 13. ОНОВЛЕННЯ МЕТАДАНИХ
# ============================================================

metadata_ref.update({
    "last_update": date.today().isoformat(),
    "indicators": INDICATORS,
    "indicators_count": len(INDICATORS),
    "last_update_records": updated_records,
    "data_sources": successful_sources,
    "pgm_price_source": "Umicore",
    "price_unit": "USD per troy ounce"
})


# ============================================================
# 14. ПЕРЕВІРКА РЕЗУЛЬТАТУ
# ============================================================

print("\nПеревірка Firebase:")

print(
    "Кількість історичних дат:",
    len(historical_ref.get() or {})
)

print(
    "Кількість поточних показників:",
    len(current_ref.get() or {})
)

print("\nПоточні ціни:")

for indicator, info in current_data.items():

    print(
        indicator,
        "—",
        info["value"],
        "дата:",
        info["date"]
    )

print("\nДжерела, які надали дані:")
print(successful_sources)

print("\nОНОВЛЕННЯ FIREBASE ЗАВЕРШЕНО!")
