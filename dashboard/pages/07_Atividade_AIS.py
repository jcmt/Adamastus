import math
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from config import DATABASE_PATH
from dashboard.common import initialise_app_data
from lotacor.database import initialise_database, load_download_history
from lotacor.ais.database import initialise_ais_database
from lotacor.ais.restrictions import (
    RESTRICTION_LAYERS,
    aggregate_event_cells,
    event_cells_geojson,
    fetch_azores_eez,
    fetch_portugal_land,
    filter_cells_by_intensity,
    fetch_restriction_areas,
    polygon_rings,
)


EEZ_COHORT = "azores_eez"
EEZ_LABEL = "Embarcações a operar na ZEE dos Açores"
EEZ_COLOUR = "#2878B5"


st.set_page_config(
    page_title="Atividade AIS · Adamastus",
    page_icon="🛰️",
    layout="wide",
)
st.title("Atividade de pesca identificada por AIS")
st.caption(
    "Eventos de pesca aparente identificados pela Global Fishing Watch. "
    "São estimativas baseadas em AIS, não observações diretas de capturas."
)

initialise_app_data()
initialise_database()
initialise_ais_database()

st.info(
    "Esta página considera exclusivamente embarcações com atividade de pesca "
    "aparente identificada dentro da ZEE dos Açores, independentemente da sua "
    "bandeira ou da frota a que pertencem. Não é feita uma distinção entre "
    "frota regional e outras frotas, uma vez que não existe ainda um registo "
    "regional validado que permita essa classificação."
)

query = """
    SELECT
        e.event_id,
        e.gfw_vessel_id,
        e.event_type,
        e.event_start,
        e.event_end,
        e.latitude,
        e.longitude,
        e.fishing_hours,
        v.vessel_name,
        v.flag,
        v.vessel_type,
        v.gear_type
    FROM ais_fishing_events AS e
    INNER JOIN ais_event_cohorts AS c USING (event_id)
    LEFT JOIN ais_vessels AS v USING (gfw_vessel_id)
    WHERE c.cohort = ?
    ORDER BY e.event_start
"""

with sqlite3.connect(DATABASE_PATH) as connection:
    events = pd.read_sql_query(query, connection, params=(EEZ_COHORT,))

if events.empty:
    st.info(
        "Ainda não existem eventos AIS para a ZEE dos Açores. Execute o coletor "
        "da Global Fishing Watch e volte a consultar esta página."
    )
    st.stop()

events["event_start"] = pd.to_datetime(
    events["event_start"], errors="coerce", utc=True
)
events["event_end"] = pd.to_datetime(
    events["event_end"], errors="coerce", utc=True
)
for column in ("latitude", "longitude", "fishing_hours"):
    events[column] = pd.to_numeric(events[column], errors="coerce")

events = events.dropna(subset=["event_start"]).copy()
if events.empty:
    st.warning("Os registos existentes não contêm datas de evento válidas.")
    st.stop()

minimum_date = events["event_start"].min().date()
maximum_date = events["event_start"].max().date()
selected_dates = st.date_input(
    "Período de análise",
    value=(minimum_date, maximum_date),
    min_value=minimum_date,
    max_value=maximum_date,
)
if isinstance(selected_dates, (tuple, list)) and len(selected_dates) == 2:
    start_date, end_date = selected_dates
    events = events[
        events["event_start"].dt.date.between(start_date, end_date)
    ].copy()

if events.empty:
    st.info("Não existem eventos no período selecionado.")
    st.stop()

vessel_count = events["gfw_vessel_id"].nunique()
event_count = events["event_id"].nunique()
fishing_hours = events["fishing_hours"].sum(min_count=1)

metric_a, metric_b, metric_c = st.columns(3)
metric_a.metric("Embarcações identificadas", f"{vessel_count:,}")
metric_b.metric("Eventos de pesca aparente", f"{event_count:,}")
metric_c.metric(
    "Horas de pesca estimadas",
    "—" if pd.isna(fishing_hours) else f"{fishing_hours:,.1f}",
)

st.subheader("Atividade AIS e volume de pescado descarregado")
st.caption(
    "Comparação entre a atividade de pesca aparente na ZEE dos Açores e o "
    "peso total descarregado registado pela LOTAÇOR (relatório regional DNA). "
    "Os eixos verticais têm escalas distintas."
)

with sqlite3.connect(DATABASE_PATH) as connection:
    landings = pd.read_sql_query(
        """
        SELECT period_start, weight_kg
        FROM observations
        WHERE query_type = 'DNA'
          AND lota_id = 'all'
          AND ilha_id = 'all'
          AND fao = 'all'
        """,
        connection,
    )

history = load_download_history()
valid_landing_months = set()
if not history.empty:
    history = history[
        (history["query_type"] == "DNA")
        & (history["lota_id"] == "all")
        & (history["ilha_id"] == "all")
        & (history["fao"] == "all")
        & (history["status"] == "success")
    ].copy()
    history["period_start"] = pd.to_datetime(
        history["period_start"], errors="coerce"
    )
    history = history.dropna(subset=["period_start"])
    valid_landing_months = set(
        history["period_start"].dt.to_period("M").unique()
    )

if not landings.empty and valid_landing_months:
    landings["period_start"] = pd.to_datetime(
        landings["period_start"], errors="coerce"
    )
    landings["weight_kg"] = pd.to_numeric(
        landings["weight_kg"], errors="coerce"
    )
    landings = landings.dropna(subset=["period_start", "weight_kg"])
    landings["period"] = landings["period_start"].dt.to_period("M")
    landings = landings[landings["period"].isin(valid_landing_months)]
    monthly_landings = (
        landings.groupby("period", as_index=False)["weight_kg"].sum()
    )
    monthly_landings["desembarques_t"] = monthly_landings["weight_kg"] / 1000
else:
    monthly_landings = pd.DataFrame(columns=["period", "desembarques_t"])

monthly_ais = (
    events.assign(period=events["event_start"].dt.to_period("M"))
    .groupby("period", as_index=False)
    .agg(
        embarcacoes=("gfw_vessel_id", "nunique"),
        eventos=("event_id", "nunique"),
        horas_de_pesca=("fishing_hours", "sum"),
    )
)

if not monthly_landings.empty:
    monthly = monthly_ais.merge(monthly_landings, on="period", how="inner")
else:
    monthly = pd.DataFrame()

if monthly.empty:
    st.warning(
        "Não existem meses em comum entre os dados AIS e os desembarques DNA "
        "da LOTAÇOR para o período selecionado. Verifique a cobertura temporal "
        "dos dois conjuntos de dados."
    )
else:
    temporal_resolution = st.radio(
        "Resolução temporal",
        options=["Mensal", "Anual"],
        horizontal=True,
        index=0,
    )
    metric_choice = st.selectbox(
        "Indicador de atividade AIS",
        options=[
            "Embarcações distintas",
            "Eventos de pesca",
            "Horas de pesca estimadas",
        ],
    )
    metric_columns = {
        "Embarcações distintas": "embarcacoes",
        "Eventos de pesca": "eventos",
        "Horas de pesca estimadas": "horas_de_pesca",
    }
    metric_labels = {
        "Embarcações distintas": "Número de embarcações",
        "Eventos de pesca": "Número de eventos",
        "Horas de pesca estimadas": "Horas de pesca estimadas",
    }
    ais_column = metric_columns[metric_choice]

    if temporal_resolution == "Mensal":
        plot_data = monthly.copy()
        plot_data["data"] = plot_data["period"].dt.to_timestamp()
        landing_label = "Desembarques LOTAÇOR (t)"
        x_title = "Mês"
        landing_column = "desembarques_t"
        landing_axis_title = "Peso descarregado (toneladas)"
    else:
        monthly_landings["year"] = monthly_landings["period"].dt.year
        months_per_year = monthly_landings.groupby("year")["period"].nunique()
        complete_years = months_per_year[months_per_year == 12].index
        annual_landing_totals = (
            monthly_landings[monthly_landings["year"].isin(complete_years)]
            .groupby("year", as_index=False)["desembarques_t"]
            .sum()
        )
        annual_ais = (
            events.assign(year=events["event_start"].dt.year)
            .groupby("year", as_index=False)
            .agg(
                embarcacoes=("gfw_vessel_id", "nunique"),
                eventos=("event_id", "nunique"),
                horas_de_pesca=("fishing_hours", "sum"),
            )
        )
        plot_data = annual_ais.merge(
            annual_landing_totals, on="year", how="inner"
        )
        if plot_data.empty:
            st.warning(
                "Não existem anos completos em comum. Selecione a resolução "
                "mensal ou recolha os meses em falta."
            )
            st.stop()
        plot_data["data"] = pd.to_datetime(
            plot_data["year"].astype(str) + "-01-01"
        )
        landing_label = "Desembarques LOTAÇOR (t)"
        x_title = "Ano"
        landing_column = "desembarques_t"
        landing_axis_title = "Peso descarregado (toneladas)"

    figure = make_subplots(specs=[[{"secondary_y": True}]])
    figure.add_trace(
        go.Scatter(
            x=plot_data["data"],
            y=plot_data[ais_column],
            name=metric_labels[metric_choice],
            mode="lines+markers",
            line={"color": EEZ_COLOUR, "width": 2.5},
            marker={"size": 7},
        ),
        secondary_y=False,
    )
    figure.add_trace(
        go.Bar(
            x=plot_data["data"],
            y=plot_data[landing_column],
            name=landing_label,
            marker_color="#E07A32",
            opacity=0.55,
        ),
        secondary_y=True,
    )
    figure.update_xaxes(title_text=x_title)
    figure.update_yaxes(
        title_text=metric_labels[metric_choice],
        secondary_y=False,
        rangemode="tozero",
    )
    figure.update_yaxes(
        title_text=landing_axis_title,
        secondary_y=True,
        rangemode="tozero",
    )
    figure.update_layout(
        legend_title_text="Indicador",
        hovermode="x unified",
        barmode="overlay",
        margin={"l": 10, "r": 10, "t": 20, "b": 10},
    )
    st.plotly_chart(figure, use_container_width=True)
    st.caption(
        "A resolução mensal inclui apenas meses com um pedido DNA concluído "
        "com sucesso e com registos AIS no período. A resolução anual inclui "
        "apenas anos com os 12 meses DNA disponíveis. O número anual de "
        "embarcações corresponde a embarcações distintas no ano, não à soma "
        "dos valores mensais. Os desembarques não representam necessariamente "
        "as capturas das embarcações identificadas por AIS."
    )

st.subheader("Distribuição espacial da atividade de pesca")
st.caption(
    "Mapa de calor dos eventos de pesca aparente detetados por AIS. A "
    "intensidade representa horas de pesca estimadas quando disponíveis; "
    "caso contrário, representa a concentração de eventos."
)

map_events = events.dropna(subset=["latitude", "longitude"]).copy()
map_events = map_events[
    map_events["latitude"].between(-90, 90)
    & map_events["longitude"].between(-180, 180)
]

if map_events.empty:
    st.info("Não existem coordenadas disponíveis para os eventos deste período.")
else:
    # Half the previous 0.1-degree grid size for finer spatial detail.
    map_cell_size = 0.05
    map_cells = aggregate_event_cells(
        map_events,
        cell_size=map_cell_size,
        minimum_events=2,
    )

    if map_cells.empty:
        st.info(
            "Não existem células com mais de um evento de pesca no período "
            "selecionado. Alargue o período para visualizar a concentração."
        )
    else:
        use_fishing_hours = (
            "fishing_hours" in map_events.columns
            and map_events["fishing_hours"].notna().all()
        )
        if use_fishing_hours:
            map_cells["intensidade"] = map_cells["horas_de_pesca"]
            colourbar_title = "Horas de pesca estimadas"
            hover_label = "Horas de pesca estimadas"
        else:
            map_cells["intensidade"] = map_cells["eventos"]
            colourbar_title = "Eventos"
            hover_label = "Eventos de pesca"

        map_cells = filter_cells_by_intensity(
            map_cells,
            minimum_intensity=1.0,
        )

        @st.cache_data(ttl=86400, show_spinner=False)
        def load_restriction_geojson():
            return fetch_restriction_areas()

        restriction_geojson = None
        try:
            with st.spinner("A carregar as áreas de restrição à pesca..."):
                restriction_geojson = load_restriction_geojson()
        except Exception as error:
            st.warning(
                "Não foi possível carregar as áreas geográficas de restrição. "
                "O mapa de atividade continua disponível. "
                f"Detalhe: {error}"
            )

        layer_options = {
            "restricoes_pesca": "Áreas cartografadas como restrição à pesca",
            "regulamentos_santa_maria": "Regulamentos de pesca – Santa Maria",
            "parque_marinho": "Parque Marinho dos Açores",
        }
        selected_layers = st.multiselect(
            "Camadas geográficas",
            options=list(layer_options),
            default=list(layer_options),
            format_func=lambda value: layer_options[value],
        )

        map_cells = map_cells.reset_index(drop=True)
        map_cells["cell_id"] = map_cells.index.astype(str)
        cells_geojson = event_cells_geojson(
            map_cells, cell_size=map_cell_size
        )

        # Logarithmic colour scaling: mask values below 1 and saturate at 300.
        colour_maximum = 300.0
        map_cells["intensidade_log"] = map_cells["intensidade"].clip(
            upper=colour_maximum
        ).map(lambda value: math.log10(value))
        log_ticks = [1, 3, 10, 30, 100, 300]
        log_tick_values = [math.log10(value) for value in log_ticks]

        heatmap = go.Figure()
        heatmap.add_trace(
            go.Choroplethmap(
                geojson=cells_geojson,
                locations=map_cells["cell_id"],
                z=map_cells["intensidade_log"],
                featureidkey="id",
                colorscale="Cividis",
                zmin=0,
                zmax=math.log10(colour_maximum),
                marker={"opacity": 0.88, "line": {"width": 0}},
                colorbar={
                    "title": colourbar_title,
                    "tickmode": "array",
                    "tickvals": log_tick_values,
                    "ticktext": [str(value) for value in log_ticks],
                },
                customdata=map_cells[["eventos", "intensidade"]].to_numpy(),
                hovertemplate=(
                    "Latitude: %{properties.latitude:.3f}<br>"
                    "Longitude: %{properties.longitude:.3f}<br>"
                    f"{hover_label}: %{{customdata[1]:.2f}}<br>"
                    "N.º de eventos na célula: %{customdata[0]}"
                    "<extra></extra>"
                ),
                name="Atividade de pesca",
            )
        )

        @st.cache_data(ttl=86400, show_spinner=False)
        def load_portugal_land_geojson():
            return fetch_portugal_land()

        try:
            with st.spinner("A carregar os contornos das ilhas..."):
                portugal_land = load_portugal_land_geojson()
            for feature in portugal_land["features"]:
                for ring in polygon_rings(feature):
                    if not ring:
                        continue
                    heatmap.add_trace(
                        go.Scattermap(
                            lon=[point[0] for point in ring],
                            lat=[point[1] for point in ring],
                            mode="lines",
                            fill="toself",
                            fillcolor="#E8E5D8",
                            line={"color": "#A9A59B", "width": 1.2},
                            name="Terra",
                            showlegend=False,
                            hoverinfo="skip",
                        )
                    )
        except Exception as error:
            st.warning(
                "Não foi possível carregar os contornos terrestres. "
                "O mapa continua disponível, mas as células podem sobrepor-se "
                f"às ilhas. Detalhe: {error}"
            )

        if restriction_geojson is not None:
            for feature in restriction_geojson["features"]:
                properties = feature.get("properties", {})
                layer_key = properties.get("adamastus_layer")
                if layer_key not in selected_layers:
                    continue

                metadata = RESTRICTION_LAYERS.get(
                    next((
                        layer_id for layer_id, layer in RESTRICTION_LAYERS.items()
                        if layer["key"] == layer_key
                    ), -1),
                    {},
                )
                display_properties = [
                    (key, value)
                    for key, value in properties.items()
                    if value not in (None, "")
                    and not key.startswith("adamastus_")
                    and key.lower() not in {
                        "objectid", "shape", "shape_area", "shape_length",
                        "globalid",
                    }
                ][:6]
                attributes_text = "<br>".join(
                    f"{key}: {value}" for key, value in display_properties
                )
                hover_text = (
                    f"{metadata.get('label', 'Área cartografada')}<br>"
                    f"{attributes_text or 'Atributos não disponibilizados'}<br>"
                    "Consultar a fonte e o regime legal aplicável."
                )

                for ring in polygon_rings(feature):
                    if not ring:
                        continue
                    heatmap.add_trace(
                        go.Scattermap(
                            lon=[point[0] for point in ring],
                            lat=[point[1] for point in ring],
                            mode="lines",
                            fill="toself",
                            fillcolor=metadata.get(
                                "fill", "rgba(80, 80, 80, 0.08)"
                            ),
                            line={
                                "color": metadata.get("colour", "#555555"),
                                "width": 1.8,
                            },
                            name=metadata.get("label", "Área cartografada"),
                            legendgroup=layer_key,
                            showlegend=False,
                            text=[hover_text] * len(ring),
                            hovertemplate="%{text}<extra></extra>",
                        )
                    )

        @st.cache_data(ttl=604800, show_spinner=False)
        def load_azores_eez_geojson():
            return fetch_azores_eez()

        try:
            with st.spinner("A carregar o limite da ZEE dos Açores..."):
                azores_eez = load_azores_eez_geojson()
            first_eez_ring = True
            for feature in azores_eez["features"]:
                for ring in polygon_rings(feature):
                    if not ring:
                        continue
                    heatmap.add_trace(
                        go.Scattermap(
                            lon=[point[0] for point in ring],
                            lat=[point[1] for point in ring],
                            mode="lines",
                            line={"color": "#00D7E7", "width": 2.5},
                            name="Limite da ZEE dos Açores",
                            legendgroup="azores_eez",
                            showlegend=first_eez_ring,
                            hovertemplate=(
                                "Limite da ZEE dos Açores"
                                "<extra></extra>"
                            ),
                        )
                    )
                    first_eez_ring = False
        except Exception as error:
            st.warning(
                "Não foi possível carregar o limite da ZEE dos Açores. "
                "O mapa de atividade continua disponível. "
                f"Detalhe: {error}"
            )

        heatmap.update_layout(
            map={
                "center": {"lat": 38.2, "lon": -28.0},
                "zoom": 4.6,
                "style": "open-street-map",
            },
            margin={"l": 0, "r": 0, "t": 10, "b": 0},
            legend_title_text="Áreas geográficas",
        )
        st.plotly_chart(heatmap, use_container_width=True)
        st.caption(
            "Os eventos foram agregados em células vetoriais de 0,1° (cerca de "
            "11 km em latitude) e apenas são representadas células com pelo "
            "menos dois eventos. A escala de cores é logarítmica, de 1 a 300; "
            "valores inferiores a 1 são omitidos e valores superiores a 300 "
            "assumem a cor máxima. O limite da ZEE dos Açores provém da "
            "Marine Regions (Flanders Marine Institute, EEZ v12, 2023); "
            "a delimitação desta fonte inclui águas arquipelágicas e internas. "
            "As células mantêm os seus limites geográficos "
            "ao ampliar o mapa, evitando a perda de detalhe causada pela "
            "rasterização e suavização de uma camada de densidade. A intensidade "
            "corresponde à soma das horas estimadas, quando disponíveis; caso "
            "contrário, corresponde ao número de eventos."
        )
        st.warning(
            "As áreas sobrepostas provêm de camadas cartográficas de planeamento "
            "Blue Azores. A sua representação não constitui, por si só, uma "
            "interpretação jurídica da proibição ou autorização de pesca. O "
            "regime depende da categoria da área, da arte de pesca, da atividade "
            "e das exceções previstas na legislação. A posição dos eventos AIS "
            "também não demonstra, por si só, que a pesca ocorreu integralmente "
            "dentro da área representada."
        )
        st.markdown(
            "Contornos terrestres: [Esri World Countries]"
            "(https://services3.arcgis.com/t6lYS2Pmd8iVx1fy/ArcGIS/rest/services/"
            "World_Countries/FeatureServer/0). "
            "Fontes geográficas: [serviço ArcGIS Blue Azores]"
            "(https://services1.arcgis.com/4TXrdeWh0RyCqPgB/ArcGIS/rest/services/"
            "Azores_Blue_Prosperity_Vectors_v2/FeatureServer). "
            "Enquadramento legal: [Decreto Legislativo Regional n.º 6/2026/A]"
            "(https://diariodarepublica.pt/dr/detalhe/decreto-legislativo-"
            "regional/6-2026-1065236029)."
        )

st.subheader("Embarcações com mais eventos")
vessels = (
    events.groupby(
        ["gfw_vessel_id", "vessel_name", "flag", "vessel_type", "gear_type"],
        dropna=False,
        as_index=False,
    )
    .agg(
        eventos=("event_id", "nunique"),
        horas_de_pesca=("fishing_hours", "sum"),
        primeiro_evento=("event_start", "min"),
        ultimo_evento=("event_end", "max"),
    )
    .sort_values("eventos", ascending=False)
    .rename(columns={
        "gfw_vessel_id": "Identificador GFW",
        "vessel_name": "Nome da embarcação",
        "flag": "Bandeira (ISO3)",
        "vessel_type": "Tipo de embarcação",
        "gear_type": "Arte de pesca",
        "eventos": "N.º de eventos",
        "horas_de_pesca": "Horas de pesca estimadas",
        "primeiro_evento": "Primeiro evento",
        "ultimo_evento": "Último evento",
    })
)
st.dataframe(vessels, use_container_width=True, hide_index=True)

st.subheader("Registo de eventos")
display_events = events[[
    "event_start", "event_end", "vessel_name", "flag", "gear_type",
    "fishing_hours", "latitude", "longitude", "gfw_vessel_id", "event_id",
]].copy()
display_events = display_events.rename(columns={
    "event_start": "Início",
    "event_end": "Fim",
    "vessel_name": "Embarcação",
    "flag": "Bandeira (ISO3)",
    "gear_type": "Arte de pesca",
    "fishing_hours": "Horas de pesca estimadas",
    "latitude": "Latitude",
    "longitude": "Longitude",
    "gfw_vessel_id": "Identificador GFW",
    "event_id": "Identificador do evento",
})
st.dataframe(
    display_events.sort_values("Início", ascending=False),
    use_container_width=True,
    hide_index=True,
)

st.caption(
    "Fonte: Global Fishing Watch, conjunto public-global-fishing-events. "
    "A cobertura AIS, a identificação das embarcações e a deteção de atividade "
    "de pesca são incompletas e sujeitas às limitações metodológicas da fonte."
)
