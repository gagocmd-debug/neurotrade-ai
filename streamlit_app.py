
import os
import requests
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="NEUROTRADE AI",
    page_icon="📈",
    layout="wide"
)

st.title("🧠 NEUROTRADE AI")
st.caption("Aktienanalyse und Paper Trading")

# API-Schlüssel sicher aus den Projekteinstellungen lesen
try:
    API_KEY = st.secrets["TWELVE_DATA_API_KEY"]
except Exception:
    API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")

st.sidebar.header("Einstellungen")

symbols = {
    "Apple (USA)": "AAPL",
    "NVIDIA (USA)": "NVDA",
    "Microsoft (USA)": "MSFT",
    "SAP (Deutschland)": "SAP:XETR",
    "Siemens (Deutschland)": "SIE:XETR",
}

selected = st.sidebar.selectbox(
    "Aktie auswählen",
    list(symbols.keys())
)

symbol = symbols[selected]

interval = st.sidebar.selectbox(
    "Zeitraum",
    ["5min", "15min", "30min", "1h"]
)

capital = st.sidebar.number_input(
    "Virtuelles Kapital (€)",
    min_value=100,
    value=2000,
    step=100
)

def get_data(symbol, interval):
    if not API_KEY:
        st.error("API-Key fehlt. Bitte TWELVE_DATA_API_KEY in den Secrets hinterlegen.")
        return None

    url = "https://api.twelvedata.com/time_series"

    params = {
        "symbol": symbol,
        "interval": interval,
        "outputsize": 200,
        "apikey": API_KEY
    }

    try:
        response = requests.get(
            url, params=params, timeout=20
        )
        response.raise_for_status()
        result = response.json()

        if "values" not in result:
            st.error(result.get("message", "Keine Kursdaten erhalten."))
            return None

        df = pd.DataFrame(result["values"])
        for col in ["open", "high", "low", "close", "volume"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.sort_values("datetime").reset_index(drop=True)
        return df

    except Exception as error:
        st.error(f"Datenabruf fehlgeschlagen: {error}")
        return None

if st.button("📡 Kursdaten laden", type="primary"):
    st.session_state["load_data"] = True

if st.session_state.get("load_data", False):
    df = get_data(symbol, interval)

    if df is not None and not df.empty:
        df["EMA 9"] = df["close"].ewm(span=9, adjust=False).mean()
        df["EMA 21"] = df["close"].ewm(span=21, adjust=False).mean()

        if "volume" in df.columns and df["volume"].fillna(0).sum() > 0:
            typical = (df["high"] + df["low"] + df["close"]) / 3
            df["VWAP"] = (
                (typical * df["volume"]).cumsum()
                / df["volume"].replace(0, pd.NA).fillna(0).cumsum()
            )
        else:
            df["VWAP"] = pd.NA

        latest = df.iloc[-1]

        st.subheader(f"Analyse: {selected}")

        col1, col2, col3 = st.columns(3)
        col1.metric("Letzter Kurs", f"{latest['close']:.2f}")
        col2.metric("EMA 9", f"{latest['EMA 9']:.2f}")
        col3.metric("EMA 21", f"{latest['EMA 21']:.2f}")

        if latest["EMA 9"] > latest["EMA 21"]:
            signal = "Möglicher Aufwärtstrend"
        elif latest["EMA 9"] < latest["EMA 21"]:
            signal = "Möglicher Abwärtstrend"
        else:
            signal = "Neutral"

        st.info(f"Analysesignal: {signal}")

        chart = df.set_index("datetime")[
            ["close", "EMA 9", "EMA 21"]
        ]
        st.line_chart(chart)

        st.subheader("Letzte Kursdaten")
        st.dataframe(
            df.tail(10).sort_values("datetime", ascending=False),
            use_container_width=True
        )

        st.caption(
            "Signale sind technische Indikatoren, keine Prognosen. "
            "Datenverfügbarkeit und Verzögerungen hängen vom Tarif ab."
        )
else:
    st.info("Wähle eine Aktie und tippe auf «Kursdaten laden».")

st.divider()
st.subheader("💶 Paper Trading")
st.metric("Virtuelles Startkapital", f"{capital:,.2f} €")
st.warning(
    "Dies ist eine Analyse-Demo. Es werden keine echten "
    "Käufe oder Verkäufe ausgeführt."
)
