import sys
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from config import DATA_DIR, DATABASE_PATH, GOOGLE_DRIVE_FOLDER_ID
from lotacor.data_sync import sync_drive_data
from analysis.analysis import prepare_observations
from lotacor.database import initialise_database, load_download_history, load_observations


MONTH_NAMES = {
    1: "Jan", 2: "Fev", 3: "Mar", 4: "Abr", 5: "Mai", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Set", 10: "Out", 11: "Nov", 12: "Dez",
}


@st.cache_resource(show_spinner=False)
def initialise_app_data():
    """Synchronise shared data once and display file-download progress."""
    database_destination = DATABASE_PATH.resolve()
    progress_bar = None
    status_text = None

    try:
        with st.status(
            "A preparar a transferência dos dados do Google Drive...",
            expanded=True,
        ) as status:
            status_text = st.empty()
            detail_text = st.empty()
            progress_bar = st.progress(0, text="A iniciar...")

            def show_sync_progress(event):
                stage = event.get("stage")
                filename = event.get("filename", "")
                file_index = event.get("file_index", 0)
                file_count = event.get("file_count", 6)

                if stage == "folder_start":
                    status_text.write(
                        "A descarregar os seis ficheiros do Google Drive..."
                    )
                    detail_text.caption(
                        "A transferência da pasta pode demorar alguns minutos."
                    )
                    progress_bar.progress(
                        0, text="A descarregar a pasta completa..."
                    )
                elif stage == "file_start":
                    destination = event.get("destination", "")
                    status_text.write(
                        f"A transferir {filename} ({file_index}/{file_count})"
                    )
                    if filename == "lotacor.db":
                        detail_text.caption(
                            f"Destino da base de dados: {destination}"
                        )
                    progress_bar.progress(
                        (file_index - 1) / file_count,
                        text=f"A transferir {filename}...",
                    )
                elif stage == "download":
                    fraction = event.get("file_fraction")
                    overall = (file_index - 1) / file_count
                    if fraction is not None:
                        overall += fraction / file_count
                        downloaded = event["downloaded_bytes"] / (1024 ** 2)
                        total = event["total_bytes"] / (1024 ** 2)
                        label = (
                            f"{filename}: {downloaded:.1f} / {total:.1f} MB "
                            f"({fraction:.0%})"
                        )
                    else:
                        label = f"A transferir {filename}..."
                    progress_bar.progress(
                        min(overall, 1.0), text=label
                    )
                elif stage == "file_complete":
                    progress_bar.progress(
                        file_index / file_count,
                        text=f"{filename} transferido e validado",
                    )
                elif stage == "complete":
                    status_text.write(event["message"])
                    detail_text.empty()
                    progress_bar.progress(1.0, text="Sincronização concluída")

            result = sync_drive_data(
                DATA_DIR,
                GOOGLE_DRIVE_FOLDER_ID,
                progress_callback=show_sync_progress,
            )
            status.update(
                label=(
                    "Dados sincronizados. Base de dados disponível em: "
                    f"{database_destination}"
                ),
                state="complete",
                expanded=False,
            )
            return result
    except Exception as exc:
        if not DATABASE_PATH.exists():
            st.error(
                "Não foi possível descarregar a base de dados do Google Drive. "
                f"Destino esperado: {database_destination}. Detalhe: {exc}"
            )
            st.stop()
        st.warning(
            "Não foi possível sincronizar os dados do Google Drive. "
            "Será utilizada a cópia local existente em: "
            f"{database_destination}. Detalhe: {exc}"
        )
        return None


@st.cache_data(ttl=60)
def get_data():
    initialise_app_data()
    initialise_database()
    observations = prepare_observations(load_observations())
    observations = observations[observations["query_type"] == "DNA"].copy()
    history = load_download_history()
    if not history.empty:
        history["period_start"] = pd.to_datetime(history["period_start"])
        history["year"] = history["period_start"].dt.year
        history["month"] = history["period_start"].dt.month
    return observations, history


def select_period(df, history, page_label="Período"):
    """Apply shared year and month filters and return data plus coverage metadata."""

    if df.empty:
        return df, [], set(), set()

    years = sorted(df["year"].dropna().astype(int).unique().tolist())
    successful = history[history["status"] == "success"].copy() if not history.empty else history
    if not successful.empty:
        successful = successful[
            (successful["query_type"] == "DNA") &
            (successful["lota_id"] == "all") &
            (successful["ilha_id"] == "all") &
            (successful["fao"] == "all")
        ]

    downloaded_months = set()
    if not successful.empty:
        downloaded_months = {
            (int(row.year), int(row.month))
            for row in successful[["year", "month"]].drop_duplicates().itertuples(index=False)
        }

    complete_years = [
        year for year in years
        if year < pd.Timestamp.today().year and all((year, month) in downloaded_months for month in range(1, 13))
    ]
    default_years = complete_years if complete_years else years

    with st.sidebar:
        st.header(page_label)
        selected_years = st.multiselect("Anos", years, default=default_years, key=f"{page_label}_years")
        selected_months = st.select_slider(
            "Meses", options=list(MONTH_NAMES), value=(1, 12),
            format_func=lambda month: MONTH_NAMES[month], key=f"{page_label}_months",
        )
        st.caption("Selecione anos completos ou um intervalo de meses nos anos escolhidos.")

    if not selected_years:
        st.info("Selecione pelo menos um ano.")
        st.stop()

    first_month, last_month = selected_months
    filtered = df[
        df["year"].isin(selected_years) & df["month"].between(first_month, last_month)
    ].copy()
    selected_month_keys = {
        (year, month)
        for year in selected_years
        for month in range(first_month, last_month + 1)
    }
    return filtered, selected_years, downloaded_months, selected_month_keys


def show_data_status(downloaded_months, selected_month_keys):
    missing = sorted(selected_month_keys - downloaded_months)
    if missing:
        st.warning(
            f"Faltam registos no histórico de descarregamento para {len(missing)} mês(es) selecionado(s). "
            "As tendências e as comparações mensais com preenchimento de zeros devem ser interpretadas com precaução."
        )
    else:
        st.success("Verificação concluída: todos os meses selecionados têm registos de descarregamento bem-sucedidos.")
