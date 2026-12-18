
import os
import requests
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="NEUROTRADE AI",
    page_icon="📈",
    layout="wide"
)

# ---------- DESIGN ----------
st.markdown("""
<style>
.stApp {
    background-color: #0b1220;
    color: #e5e7eb;
}
[data-testid="stSidebar"] {
    background-color: #111827;
}
div[data-testid="stMetric"] {
    background: #172235;
    padding: 16px;
    border-radius: 12px;
}
</style>
""", unsafe_allow_html=True)

st.title("🧠 NEUROTRADE AI")
st.caption("Professional Trading Dashboard · Paper Trading Only")

# ---------- API ----------
try:
    API_KEY = st.secrets["TWELVE_DATA_API_KEY"]
except Exception:
    API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")

# ---------- WATCHLIST ----------
symbols = {
    "Apple": ("AAPL", "USD"),
    "NVIDIA": ("NVDA", "USD"),
    "Microsoft": ("MSFT", "USD"),
    "Amazon": ("AMZN", "USD"),
    "SAP": ("SAP:XETR", "EUR"),
    "Siemens": ("SIE:XETR", "EUR"),
    "Allianz": ("ALV:XETR", "EUR"),
    "Deutsche Telekom": ("DTE:XETR", "EUR"),
}

st.sidebar.header("⚙️ Einstellungen")

stock_name = st.sidebar.selectbox(
    "Aktie auswählen", list(symbols.keys())
)

symbol, currency = symbols[stock_name]

interval = st.sidebar.selectbox(
    "Zeitintervall",
    ["5min", "15min", "30min", "1h"]
)

capital = st.sidebar.number_input(
    "Virtuelles Startkapital (€)",
    min_value=100,
    max_value=100000,
    value=2000,
    step=100
)

# ---------- MARKET DATA ----------
@st.cache_data(ttl=60)
def get_data(symbol, interval):
    if not API_KEY:
        raise ValueError("API-Key fehlt in den App-Secrets.")

    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": 200,
            "apikey": API_KEY
        },
        timeout=20
    )

    response.raise_for_status()
    result = response.json()

    if "values" not in result:
        raise ValueError(
            result.get("message", "Keine Kursdaten erhalten.")
        )

    df = pd.DataFrame(result["values"])

    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.sort_values("datetime").reset_index(drop=True)

    return df.dropna(subset=["close"])

# ---------- INDICATORS ----------
def calculate_indicators(df):
    df = df.copy()

    df["EMA 9"] = df["close"].ewm(
        span=9, adjust=False
    ).mean()

    df["EMA 21"] = df["close"].ewm(
        span=21, adjust=False
    ).mean()

    typical = (
        df["high"] + df["low"] + df["close"]
    ) / 3

    volume = df["volume"].fillna(0)

    cumulative_volume = volume.cumsum()

    df["VWAP"] = (
        (typical * volume).cumsum()
        / cumulative_volume.replace(0, float("nan"))
    )

    return df

def get_signal(row):
    if pd.isna(row["VWAP"]):
        return "DATEN FEHLEN"

    if (
        row["EMA 9"] > row["EMA 21"]
        and row["close"] > row["VWAP"]
    ):
        return "KAUFKANDIDAT"

    if (
        row["EMA 9"] < row["EMA 21"]
        and row["close"] < row["VWAP"]
    ):
        return "AUSSTIEG / ABWÄRTSTREND"

    return "ABWARTEN"

# ---------- SESSION STATE ----------
if "position" not in st.session_state:
    st.session_state.position = None

if "trade_history" not in st.session_state:
    st.session_state.trade_history = []

# ---------- DASHBOARD ----------
st.divider()

left, right = st.columns([3, 1])

with left:
    st.subheader(f"📊 {stock_name} ({symbol})")

with right:
    st.caption("Datenanbieter: Twelve Data")

if st.button("🔄 Marktdaten aktualisieren", type="primary"):
    st.cache_data.clear()

try:
    df = get_data(symbol, interval)
    df = calculate_indicators(df)

    latest = df.iloc[-1]
    previous = df.iloc[-2] if len(df) > 1 else latest
    signal = get_signal(latest)

    price = float(latest["close"])

    # METRICS
    c1, c2, c3, c4 = st.columns(4)

    c1.metric(
        "Aktueller Kurs",
        f"{price:.2f} {currency}"
    )

    c2.metric(
        "EMA 9",
        f"{latest['EMA 9']:.2f}"
    )

    c3.metric(
        "EMA 21",
        f"{latest['EMA 21']:.2f}"
    )

    c4.metric(
        "VWAP",
        f"{latest['VWAP']:.2f}"
        if pd.notna(latest["VWAP"]) else "N/A"
    )

    # SIGNAL
    st.subheader("🧠 Handelssignal")

    if signal == "KAUFKANDIDAT":
        st.success("🟢 " + signal)
    elif signal == "AUSSTIEG / ABWÄRTSTREND":
        st.error("🔴 " + signal)
    else:
        st.warning("🟡 " + signal)

    st.caption(
        "Das Signal basiert auf EMA 9, EMA 21 und VWAP. "
        "Es ist keine garantierte Prognose."
    )

    # CHART
    st.subheader("📈 Kursdiagramm")

    chart = df.set_index("datetime")[
        ["close", "EMA 9", "EMA 21", "VWAP"]
    ]

    st.line_chart(chart, height=400)

    # PAPER TRADING
    st.divider()
    st.subheader("💶 Virtuelles Paper Trading")

    st.write(
        f"Virtuelles Ausgangskapital: **{capital:,.2f} EUR**"
    )

    position = st.session_state.position

    if position is None:
        trade_value = st.number_input(
            f"Virtueller Positionswert ({currency})",
            min_value=10.0,
            value=100.0,
            step=10.0
        )

        if st.button("Virtuell kaufen"):
            quantity = trade_value / price

            st.session_state.position = {
                "symbol": symbol,
                "entry": price,
                "quantity": quantity,
                "currency": currency
            }

            st.success("Virtuelle Position eröffnet.")
            st.rerun()

    else:
        st.info(
            f"Offene Position: {position['symbol']} "
            f"bei {position['entry']:.2f} "
            f"{position['currency']}"
        )

        unrealized = (
            price - position["entry"]
        ) * position["quantity"]

        st.metric(
            "Unrealisierter Gewinn / Verlust",
            f"{unrealized:+.2f} {currency}"
        )

        if st.button("Virtuell verkaufen"):
            st.session_state.trade_history.append({
                "Aktie": position["symbol"],
                "Einstieg": position["entry"],
                "Ausstieg": price,
                "Ergebnis": unrealized,
                "Währung": currency
            })

            st.session_state.position = None

            st.success("Position geschlossen.")
            st.rerun()

    # HISTORY
    st.divider()
    st.subheader("📚 Trade-Historie")

    if st.session_state.trade_history:
        st.dataframe(
            pd.DataFrame(st.session_state.trade_history),
            use_container_width=True
        )
    else:
        st.info("Noch keine abgeschlossenen Trades.")

    st.caption(
        f"Letzter Datenzeitpunkt: {latest['datetime']}"
    )

except Exception as error:
    st.error(f"Fehler: {error}")

    st.info(
        "Prüfe API-Key, Symbol, Datenkontingent und "
        "Verfügbarkeit des gewählten Marktes."
    )

st.divider()

st.warning(
    "PAPER TRADING: Diese Anwendung führt ausschließlich "
    "virtuelle Trades aus. Keine Verbindung zu einem Broker."
)
