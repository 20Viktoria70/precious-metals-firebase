
import json

import streamlit as st
import pandas as pd
import plotly.express as px
import firebase_admin

from firebase_admin import credentials, db


# Налаштування сторінки
st.set_page_config(
    page_title="Precious Metals Dashboard",
    page_icon="📊",
    layout="wide"
)

st.title("📊 Precious Metals Dashboard")
st.caption("Інформаційна панель аналізу цін на дорогоцінні метали")


# Список дорогоцінних металів
METALS = [
    "Gold",
    "Silver",
    "Platinum",
    "Palladium",
    "Rhodium",
    "Iridium",
    "Ruthenium"
]


# Підключення до Firebase
@st.cache_resource
def connect_firebase():
    credentials_json = json.loads(
        st.secrets["FIREBASE_CREDENTIALS_JSON"]
    )

    firebase_credential = credentials.Certificate(credentials_json)

    if not firebase_admin._apps:
        firebase_admin.initialize_app(
            firebase_credential,
            {
                "databaseURL": st.secrets["FIREBASE_DATABASE_URL"]
            }
        )

    return db.reference("historical_prices")


# Завантаження історичних даних
@st.cache_data(ttl=300)
def load_data():
    reference = connect_firebase()
    data = reference.get()

    if not data:
        return pd.DataFrame()

    df = pd.DataFrame.from_dict(data, orient="index")

    df.index.name = "Date"
    df = df.reset_index()

    df["Date"] = pd.to_datetime(
        df["Date"],
        errors="coerce"
    )

    for metal in METALS:
        if metal in df.columns:
            df[metal] = pd.to_numeric(
                df[metal],
                errors="coerce"
            )

    df = df.dropna(subset=["Date"])
    df = df.sort_values("Date")

    return df


# Отримання даних
try:
    df = load_data()

    if df.empty:
        st.warning("У Firebase немає історичних даних.")
        st.stop()

except Exception as error:
    st.error(f"Помилка підключення до Firebase: {error}")
    st.stop()


# Перевірка найбільших значень Gold
if "Gold" in df.columns:
    st.subheader("Перевірка історичних даних Gold")

    top_gold = df[["Date", "Gold"]].dropna()
    top_gold = top_gold.nlargest(10, "Gold")

    st.dataframe(top_gold, use_container_width=True)


# Бокова панель
st.sidebar.header("Налаштування")

available_metals = [
    metal for metal in METALS
    if metal in df.columns and df[metal].notna().any()
]

selected_metals = st.sidebar.multiselect(
    "Оберіть дорогоцінні метали:",
    available_metals,
    default=available_metals[:2]
)

min_date = df["Date"].min().date()
max_date = df["Date"].max().date()

selected_period = st.sidebar.date_input(
    "Оберіть період:",
    value=(min_date, max_date),
    min_value=min_date,
    max_value=max_date
)


# Кількість попередніх днів
days_count = st.sidebar.slider(
    "Кількість попередніх днів:",
    min_value=1,
    max_value=30,
    value=7
)



# Графік цін
st.subheader("Динаміка цін на дорогоцінні метали")

if not selected_metals:
    st.info("Оберіть хоча б один метал.")

elif len(selected_period) != 2:
    st.info("Оберіть початкову та кінцеву дату.")

else:
    start_date, end_date = selected_period

    filtered_df = df[
        (df["Date"].dt.date >= start_date) &
        (df["Date"].dt.date <= end_date)
    ]

    chart_df = filtered_df[
        ["Date"] + selected_metals
    ].melt(
        id_vars="Date",
        var_name="Metal",
        value_name="Price"
    )

    chart_df = chart_df.dropna(subset=["Price"])

    # Виключення аномальних значень Gold з графіка
    chart_df.loc[
        (chart_df["Metal"] == "Gold") &
        (chart_df["Price"] > 10000),
        "Price"
    ] = None

    if chart_df["Price"].notna().sum() == 0:
        st.warning("За обраний період немає коректних даних.")

    else:
        fig = px.line(
            chart_df,
            x="Date",
            y="Price",
            color="Metal",
            title="Зміна цін на дорогоцінні метали",
            labels={
                "Date": "Дата",
                "Price": "Ціна",
                "Metal": "Метал"
            }
        )

        fig.update_layout(
            hovermode="x unified",
            xaxis_title="Дата",
            yaxis_title="Ціна"
        )

        st.plotly_chart(
            fig,
            use_container_width=True
        )



# Таблиця попередніх цін
st.subheader("Ціни за попередні дні")

if selected_metals:
    recent_df = df[
        ["Date"] + selected_metals
    ].dropna(
        subset=selected_metals,
        how="all"
    )

    recent_df = recent_df.sort_values(
        "Date",
        ascending=False
    ).head(days_count)

    recent_df["Date"] = recent_df["Date"].dt.strftime(
        "%d.%m.%Y"
    )

    st.dataframe(
        recent_df,
        use_container_width=True,
        hide_index=True
    )

st.caption("Джерело даних: Firebase Realtime Database")
st.caption("Дані оновлюються автоматично через GitHub Actions.")
