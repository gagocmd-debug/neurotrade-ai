
import os
import requests
import pandas as pd
import streamlit as st

# ==========================================
# NEUROTRADE AI 2.1
# White Trading Dashboard
# Paper Trading Only
# ==========================================

st.set_page_config(
    page_title="NEUROTRADE AI",
    page_icon="📈",
    layout="wide"
)

# ==========================================
# WHITE DESIGN
# ==========================================

st.markdown("""
<style>
.stApp {
    background: #ffffff !important;
    color: #172033 !important;
}

[data-testid="stHeader"] {
    background: #ffffff !important;
}

[data-testid="stSidebar"] {
    background: #f5f7fb !important;
    border-right: 1px solid #e5eaf1;
}

[data-testid="stMetric"] {
    background: #f5f8fc;
    border: 1px solid #e2e8f0;
    padding: 18px;
    border-radius: 12px;
}

h1, h2, h3, p, label {
    color: #172033 !important;
}

.stButton > button {
    background: #1769e0;
    color: white;
    border: none;
    border-radius: 9px;
    font-weight: 600;
}

.stButton > button:hover {
    background: #1054b8;
    color: white;
    border: none;
}

div[data-baseweb="select"] {
    background: white;
}

[data-testid="stAlert"] {
    border-radius: 10px;
}

hr {
    border-color: #e5eaf1;
}
</style>
""", unsafe_allow_html=True)

# ==========================================
# API KEY
# ==========================================

try:
    API_KEY = st.secrets["TWELVE_DATA_API_KEY"]
except Exception:
    API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")

# ==========================================
# WATCHLIST
# ==========================================

symbols = {
    "Apple": ("AAPL", "USD"),
    "NVIDIA": ("NVDA", "USD"),
    "Microsoft": ("MSFT", "USD"),
    "Amazon": ("AMZN", "USD"),
    "Alphabet": ("GOOGL", "USD"),
    "SAP": ("SAP:XETR", "EUR"),
    "Siemens": ("SIE:XETR", "EUR"),
    "Allianz": ("ALV:XETR", "EUR"),
    "Deutsche Telekom": ("DTE:XETR", "EUR"),
    "Mercedes-Benz": ("MBG:XETR", "EUR")
}

# ==========================================
# SIDEBAR
# ==========================================

st.sidebar.title("⚙️ Einstellungen")

stock_name = st.sidebar.selectbox(
    "Aktie auswählen",
    list(symbols.keys())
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

st.sidebar.divider()

st.sidebar.caption("NEUROTRADE AI")
st.sidebar.caption("Version 2.1 · Paper Trading")

# ==========================================
# MARKET DATA
# ==========================================

@st.cache_data(ttl=60)
def get_data(symbol, interval, api_key):

    if not api_key:
        raise ValueError("API-Key fehlt in den App-Secrets.")

    url = "https://api.twelvedata.com/time_series"

    params = {
        "symbol": symbol,
        "interval": interval,
        "outputsize": 200,
        "apikey": api_key
    }

    response = requests.get(
        url,
        params=params,
        timeout=25
    )

    response.raise_for_status()
    result = response.json()

    if "values" not in result:
        raise ValueError(
            result.get("message", "Keine Kursdaten erhalten.")
        )

    df = pd.DataFrame(result["values"])

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(
            df[col], errors="coerce"
        )

    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(
            df["volume"], errors="coerce"
        ).fillna(0)
    else:
        df["volume"] = 0

    df["datetime"] = pd.to_datetime(
        df["datetime"]
    )

    df = df.sort_values(
        "datetime"
    ).reset_index(drop=True)

    return df.dropna(
        subset=["open", "high", "low", "close"]
    )

# ==========================================
# TECHNICAL INDICATORS
# ==========================================

def calculate_indicators(df):

    df = df.copy()

    df["EMA 9"] = df["close"].ewm(
        span=9,
        adjust=False
    ).mean()

    df["EMA 21"] = df["close"].ewm(
        span=21,
        adjust=False
    ).mean()

    typical_price = (
        df["high"] +
        df["low"] +
        df["close"]
    ) / 3

    volume = df["volume"]

    cumulative_volume = volume.cumsum()

    df["VWAP"] = (
        (typical_price * volume).cumsum()
        / cumulative_volume.replace(0, float("nan"))
    )

    df["Momentum"] = df["close"].pct_change(5) * 100

    return df

# ==========================================
# SIGNAL ENGINE
# ==========================================

def calculate_signal(row):

    if pd.isna(row["VWAP"]):
        return "DATEN FEHLEN"

    if (
        row["EMA 9"] > row["EMA 21"]
        and row["close"] > row["VWAP"]
        and row["Momentum"] > 0
    ):
        return "KAUFKANDIDAT"

    if (
        row["EMA 9"] < row["EMA 21"]
        and row["close"] < row["VWAP"]
        and row["Momentum"] < 0
    ):
        return "ABWÄRTSTREND"

    return "ABWARTEN"

# ==========================================
# SESSION STATE
# ==========================================

if "position" not in st.session_state:
    st.session_state.position = None

if "history" not in st.session_state:
    st.session_state.history = []

if "realized_pnl" not in st.session_state:
    st.session_state.realized_pnl = 0.0

# ==========================================
# HEADER
# ==========================================

st.title("🧠 NEUROTRADE AI")

st.caption(
    "Professional Stock Analysis · "
    "US Markets · German Markets · Paper Trading"
)

st.divider()

# ==========================================
# DATA LOADING
# ==========================================

col_title, col_refresh = st.columns([4, 1])

with col_title:
    st.subheader(
        f"📊 {stock_name} ({symbol})"
    )

with col_refresh:
    refresh = st.button(
        "🔄 Aktualisieren",
        use_container_width=True
    )

if refresh:
    st.cache_data.clear()

# ==========================================
# MAIN DASHBOARD
# ==========================================

try:

    df = get_data(
        symbol,
        interval,
        API_KEY
    )

    df = calculate_indicators(df)

    if len(df) < 22:
        st.warning(
            "Es sind noch zu wenige Kursdaten "
            "für die vollständige Analyse vorhanden."
        )
    else:

        latest = df.iloc[-1]

        price = float(latest["close"])
        ema9 = float(latest["EMA 9"])
        ema21 = float(latest["EMA 21"])

        vwap = latest["VWAP"]
        momentum = latest["Momentum"]

        signal = calculate_signal(latest)

        # ==================================
        # METRICS
        # ==================================

        st.subheader("Marktübersicht")

        c1, c2, c3, c4 = st.columns(4)

        c1.metric(
            "Letzter Kurs",
            f"{price:.2f} {currency}"
        )

        c2.metric(
            "EMA 9",
            f"{ema9:.2f}"
        )

        c3.metric(
            "EMA 21",
            f"{ema21:.2f}"
        )

        c4.metric(
            "Momentum",
            f"{momentum:.2f}%"
            if pd.notna(momentum)
            else "N/A"
        )

        # ==================================
        # SIGNAL
        # ==================================

        st.divider()

        st.subheader("🧠 Handelssignal")

        if signal == "KAUFKANDIDAT":
            st.success("🟢 " + signal)

        elif signal == "ABWÄRTSTREND":
            st.error("🔴 " + signal)

        else:
            st.warning("🟡 " + signal)

        if pd.notna(vwap):
            st.write(
                f"VWAP: **{vwap:.2f} {currency}**"
            )
        else:
            st.info(
                "VWAP nicht verfügbar. "
                "Möglicherweise fehlen Volumendaten."
            )

        st.caption(
            "Technische Analyse auf Basis von EMA 9, "
            "EMA 21, VWAP und Momentum. "
            "Keine garantierte Prognose."
        )

        # ==================================
        # CHART
        # ==================================

        st.divider()

        st.subheader("📈 Kursdiagramm")

        chart = df.set_index("datetime")[
            ["close", "EMA 9", "EMA 21", "VWAP"]
        ]

        st.line_chart(
            chart,
            height=420
        )

        # ==================================
        # PAPER TRADING
        # ==================================

        st.divider()

        st.subheader("💶 Paper Trading")

        p1, p2 = st.columns(2)

        p1.metric(
            "Virtuelles Startkapital",
            f"{capital:,.2f} €"
        )

        p2.metric(
            "Realisierter Gewinn / Verlust",
            f"{st.session_state.realized_pnl:+.2f} €"
        )

        position = st.session_state.position

        if position is None:

            st.write("Neue virtuelle Position")

            trade_value = st.number_input(
                f"Positionswert ({currency})",
                min_value=10.0,
                value=100.0,
                step=10.0
            )

            if st.button(
                "🟢 Virtuell kaufen",
                use_container_width=True
            ):

                if currency != "EUR":
                    st.warning(
                        "Das virtuelle Konto ist in EUR. "
                        "Für USD-Trades muss erst eine "
                        "Währungsumrechnung ergänzt werden."
                    )

                elif trade_value > capital:
                    st.error(
                        "Der Positionswert übersteigt "
                        "das virtuelle Startkapital."
                    )

                else:

                    st.session_state.position = {
                        "symbol": symbol,
                        "entry": price,
                        "quantity": trade_value / price,
                        "currency": currency,
                        "value": trade_value
                    }

                    st.success(
                        "Virtuelle Position eröffnet."
                    )

                    st.rerun()

        else:

            st.info(
                f"Offene Position: {position['symbol']} "
                f"bei {position['entry']:.2f} "
                f"{position['currency']}"
            )

            if position["symbol"] == symbol:

                unrealized = (
                    price - position["entry"]
                ) * position["quantity"]

                st.metric(
                    "Unrealisierter Gewinn / Verlust",
                    f"{unrealized:+.2f} {currency}"
                )

                if st.button(
                    "🔴 Virtuell verkaufen",
                    use_container_width=True
                ):

                    st.session_state.history.append({
                        "Aktie": position["symbol"],
                        "Einstieg": position["entry"],
                        "Ausstieg": price,
                        "Ergebnis": unrealized,
                        "Währung": currency
                    })

                    if currency == "EUR":
                        st.session_state.realized_pnl += unrealized

                    st.session_state.position = None

                    st.success(
                        "Virtuelle Position geschlossen."
                    )

                    st.rerun()

            else:
                st.warning(
                    "Bitte wähle die Aktie deiner "
                    "offenen Position aus, um sie zu verwalten."
                )

        # ==================================
        # HISTORY
        # ==================================

        st.divider()

        st.subheader("📚 Trade-Historie")

        if st.session_state.history:

            history_df = pd.DataFrame(
                st.session_state.history
            )

            st.dataframe(
                history_df,
                use_container_width=True
            )

        else:

            st.info(
                "Noch keine abgeschlossenen Trades."
            )

        # ==================================
        # RAW DATA
        # ==================================

        with st.expander("Letzte Kursdaten anzeigen"):

            st.dataframe(
                df.tail(15).sort_values(
                    "datetime",
                    ascending=False
                ),
                use_container_width=True
            )

        st.caption(
            f"Letzter Datenzeitpunkt: {latest['datetime']}"
        )

except Exception as error:

    st.error(
        f"Marktdaten konnten nicht geladen werden: {error}"
    )

    st.info(
        "Bitte prüfe den API-Key, das Datenkontingent, "
        "das gewählte Symbol und die Marktverfügbarkeit."
    )

# ==========================================
# FOOTER
# ==========================================

st.divider()

st.info(
    "NEUROTRADE AI · Paper Trading Only. "
    "Es werden keine echten Börsenorders ausgeführt."
)
