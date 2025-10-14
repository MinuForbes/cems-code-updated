
import os
import warnings as wr
import dash
from dash.dependencies import Input, Output, State
import pandas as pd
import plotly.express as px
import joblib
from dash import dcc, html, dash_table
from dash import ctx
from datetime import datetime, timedelta
import pandas as pd
import dash
import sqlite3
import tempfile
from google.cloud import storage

wr.filterwarnings("ignore")

# Simple cache for aggregated report
global_agg_cache = {'data': None, 'timestamp': None}

def download_sqlite_from_gcs(bucket_name, gcs_path, local_filename="training_summary.db"):
    """
    Downloads a SQLite DB file from a given Google Cloud Storage (GCS) bucket and path.
    """
    try:
        storage_client = storage.Client()
        bucket = storage_client.bucket(bucket_name)
        blob = bucket.blob(gcs_path)

        if not blob.exists():
            print(f"❌ SQLite DB file not found in GCS: {gcs_path}")
            return None

        temp_dir = tempfile.mkdtemp()
        local_path = os.path.join(temp_dir, local_filename)
        blob.download_to_filename(local_path)

        print(f"✅ SQLite DB successfully downloaded to: {local_path}")
        return local_path
    except Exception as e:
        print(f"❌ Error downloading SQLite DB from GCS: {e}")
        return None

# Download from GCS at startup
GCS_BUCKET = "cems-models"
GCS_FOLDER = "models_test1_3Industries"
GCS_DB_PATH = f"{GCS_FOLDER}/training_summary.db"

local_db_path = download_sqlite_from_gcs(GCS_BUCKET, GCS_DB_PATH)

if local_db_path:
    try:
        conn = sqlite3.connect(local_db_path)
        final_df = pd.read_sql_query("SELECT * FROM training_summary", conn)
        conn.close()
        print("✅ Data loaded from SQLite DB.")
    except Exception as e:
        print(f"❌ Error reading SQLite DB: {e}")
        final_df = pd.DataFrame(columns=['company', 'unit', 'parameter', 'model_file'])
else:
    print("❌ Failed to load SQLite DB from GCS.")
    final_df = pd.DataFrame(columns=['company', 'unit', 'parameter', 'model_file'])

# App initialization
app = dash.Dash(__name__, title="CEMS Forecasting - Test")
server = app.server

app.layout = html.Div([
    html.Div([
        html.H1("CEMS Forecasting", style={"display": "inline-block", "margin-right": "30px"}),

        html.Div([
            html.Button("Download Aggregated Report", id="download-agg-btn", style={"margin": "10px"}),
            dcc.Loading(
                id="loading-download-agg",
                type="default",
                children=html.Div(id="loading-output-agg")
            ),
            dcc.Download(id="download-agg-xlsx"),
        ], style={"float": "right"})
    ], style={"textAlign": "center", "marginBottom": "20px", "overflow": "hidden"}),

    html.Label("Select Company:"),
    dcc.Dropdown(
        id="company-dropdown",
        options=[{"label": company, "value": company} for company in final_df["company"].unique()],
        value=None,
    ),

    html.Label("Select Unit:"),
    dcc.Dropdown(id="unit-dropdown"),

    html.Label("Select Parameter:"),
    dcc.Dropdown(id="parameter-dropdown"),

    html.Button("Run Forecast", id="run-button"),

    dcc.Graph(id="forecast-plot"),

    html.Div(id="warning-text", style={"color": "red", "font-weight": "bold", "margin": "14px 0"}),

    dash_table.DataTable(
        id='updated-data-table',
        columns=[{"name": "date", "id": "date"},
                 {"name": "predicted values", "id": "predicted values"}],
        data=[],
        page_size=10,
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left'}
    ),

    html.Br(),
    html.Button("Download.xlsx", id="download-button", n_clicks=0),
    dcc.Download(id="download-dataframe-xlsx")
])


def download_model_from_gcs(model_filename):
    try:
        GCS_BUCKET_NAME = "cems-models"

        storage_client = storage.Client()
        bucket = storage_client.bucket(GCS_BUCKET_NAME)
        blob = bucket.blob(f"{GCS_FOLDER}/{model_filename}")
        if not blob.exists():
            return None
        temp_dir = tempfile.mkdtemp()
        local_model_path = os.path.join(temp_dir, model_filename)
        blob.download_to_filename(local_model_path)
        return local_model_path
    except Exception as e:
        print(f"❌ Error downloading model from GCS: {e}")
        return None

def get_maintenance_dates(df, parameter, value_col='predicted values', date_col='date'):
    """
    Returns (close_maint_date, req_maint_date) as strings or empty if not found.
    For Choking/Opacity: crossing up thresholds 90, 100.
    For Pressure/Detectors: crossing down thresholds 8000, 7000.
    """
    close_maint = ''
    req_maint = ''
    df = df.sort_values(date_col)
    # Use float for safety
    vals = df[value_col].astype(float).values
    dates = df[date_col].values
    if parameter in ['Choking (%)', 'Opacity (%)']:
        # Crossing up 90 (close), 100 (required)
        prev = None
        for i, v in enumerate(vals):
            if prev is not None and prev < 90 <= v and close_maint == '':
                close_maint = dates[i]
            if prev is not None and prev < 100 <= v and req_maint == '':
                req_maint = dates[i]
            prev = v
    elif parameter in ['Pressure', 'Detector1', 'Detector2', 'Detector3', 'Detector4', 'Detector5', 'Dust_Detector1', 'Dust_Detector2']:
        # Crossing down 8000 (close), 7000 (required)
        prev = None
        for i, v in enumerate(vals):
            if prev is not None and prev > 8000 >= v and close_maint == '':
                close_maint = dates[i]
            if prev is not None and prev > 7000 >= v and req_maint == '':
                req_maint = dates[i]
            prev = v
    def fmt(val):
        if pd.isnull(val) or val == '':
            return 'NA'
        try:
            return pd.to_datetime(val).strftime('%Y-%m-%d %H:%M')
        except Exception:
            return str(val)
    return fmt(close_maint), fmt(req_maint)

@app.callback(
    Output("unit-dropdown", "options"),
    Input("company-dropdown", "value")
)
def update_units(selected_company):
    if not selected_company:
        return []
    units = final_df[final_df["company"] == selected_company]["unit"].unique().tolist()
    return [{"label": unit, "value": unit} for unit in units]

@app.callback(
    Output("parameter-dropdown", "options"),
    Input("unit-dropdown", "value"),
    Input("company-dropdown", "value")
)
def update_parameters(selected_unit, selected_company):
    if not selected_unit or not selected_company:
        return []
    df = final_df[
        (final_df["company"] == selected_company) &
        (final_df["unit"] == selected_unit)
    ]
    parameters = df["parameter"].unique().tolist()
    return [{"label": param, "value": param} for param in parameters]

@app.callback(
    [Output("forecast-plot", "figure"),
     Output("updated-data-table", "data"),
     Output("warning-text", "children")],
    Input("run-button", "n_clicks"),
    State("parameter-dropdown", "value"),
    State("unit-dropdown", "value"),
    State("company-dropdown", "value")
)
def forecast_plot(n_clicks, selected_parameter, selected_unit, selected_company):
    if not n_clicks or not selected_parameter or not selected_unit or not selected_company:
        return {"data": [], "layout": {"title": "No Data Available"}}, [], "No Data Available"

    try:
        print('\n 1. CODE STARTS')

        warnings_list = []

        model_name = final_df[
            (final_df["company"] == selected_company) &
            (final_df["unit"] == selected_unit) &
            (final_df["parameter"] == selected_parameter)
        ]["model_file"].values

        print('\n 2. PARAMETERS')
        print(selected_company)
        print(selected_unit)
        print(selected_parameter)

        if len(model_name) == 0:
            return {"data": [], "layout": {"title": "Model not found"}}, [], "Model not found"

        local_model_path = download_model_from_gcs(model_name[0])

        print('\n LOCAL MODEL PATH')
        print(local_model_path)

        if not local_model_path or not os.path.exists(local_model_path):
            return {"data": [], "layout": {"title": f"Model not found in GCS: {model_name[0]}"}}, [], f"Model not found in GCS: {model_name[0]}"

        model = joblib.load(local_model_path)

        if hasattr(model, "make_future_dataframe") and callable(model.make_future_dataframe):
            df_temp = model.make_future_dataframe(periods=0)
            df = model.predict(df_temp)

            if df.empty or "ds" not in df.columns or df["ds"].isnull().all():
                raise ValueError("The ds column is empty or missing in the actual data.")

            future = model.make_future_dataframe(periods=365 * 24, freq="1H")
            forecast = model.predict(future)

            if forecast.empty or "ds" not in forecast.columns or forecast["ds"].isnull().all():
                raise ValueError("The ds column is empty or missing in the forecast data.")

            forecast['yhat'] = forecast['yhat'].apply(lambda x: max(x, 0))
            forecast['yhat_lower'] = forecast['yhat'] * 0.95
            forecast['yhat_upper'] = forecast['yhat'] * 1.05

            old_data = forecast[['ds', 'yhat']].copy()
            last_actual_timestamp = df["ds"].max()
            one_year_later = last_actual_timestamp + pd.DateOffset(years=1)
            forecast_after_actual = forecast[(forecast["ds"] > last_actual_timestamp) & (forecast["ds"] <= one_year_later)]

            updated_data = pd.concat([old_data, forecast_after_actual])

            fig = px.line()
            fig.add_scatter(x=df["ds"], y=df["trend"], mode="lines", name="Actual Data")
            fig.add_scatter(x=forecast_after_actual["ds"], y=forecast_after_actual["yhat"], mode="lines", name="Forecasted Data")
            fig.add_scatter(x=forecast_after_actual["ds"], y=forecast_after_actual["yhat_lower"], mode="lines", name="Lower Bound", line=dict(dash="dash", color="gray"))
            fig.add_scatter(x=forecast_after_actual["ds"], y=forecast_after_actual["yhat_upper"], mode="lines", name="Upper Bound", line=dict(dash="dash", color="gray"))

            unique_months = pd.date_range(start=last_actual_timestamp, end=one_year_later, freq='MS')
            for month in unique_months:
                fig.add_vline(x=month, line=dict(color="lightgray", dash="dot", width=3))

            shown_legends = set()

            def add_unique_scatter(fig, x, y, name, color, size=10):
                if name not in shown_legends:
                    fig.add_scatter(x=[x], y=[y], mode="markers", name=name,
                                    marker=dict(color=color, size=size), showlegend=True)
                    shown_legends.add(name)
                else:
                    fig.add_scatter(x=[x], y=[y], mode="markers", name=name,
                                    marker=dict(color=color, size=size), showlegend=False)

            if selected_parameter in ['Choking (%)', 'Opacity (%)']:
                def get_threshold_crossing(data, threshold):
                    prev = None
                    for _, row in data.iterrows():
                        if prev is not None and prev < threshold <= row['yhat']:
                            return row
                        prev = row['yhat']
                    return None

                point_100 = get_threshold_crossing(forecast_after_actual, 100)
                if point_100 is not None:
                    add_unique_scatter(fig, point_100['ds'], point_100['yhat'], "Maintenance required", "brown")
                    warnings_list.append(f"\u26A0\uFE0F Maintenance required on: {point_100['ds'].strftime('%d-%m-%Y')}")

                point_90 = get_threshold_crossing(forecast_after_actual, 90)
                if point_90 is not None:
                    add_unique_scatter(fig, point_90['ds'], point_90['yhat'], "Close to maintenance", "blue")
                    warnings_list.append(f"\u26A0\uFE0F Close to Maintenance date: {point_90['ds'].strftime('%d-%m-%Y')}")

            if selected_parameter in ['Pressure', 'Detector1', 'Detector2', 'Detector3', 'Detector4', 'Detector5', 'Dust_Detector1', 'Dust_Detector2']:
                def get_threshold_crossing(data, threshold):
                    prev = None
                    for _, row in data.iterrows():
                        if prev is not None and prev > threshold >= row['yhat']:
                            return row
                        prev = row['yhat']
                    return None

                point_7000 = get_threshold_crossing(forecast_after_actual, 7000)
                if point_7000 is not None:
                    add_unique_scatter(fig, point_7000['ds'], point_7000['yhat'], "Maintenance required", "brown")
                    warnings_list.append(f"\u26A0\uFE0F Maintenance required on: {point_7000['ds'].strftime('%d-%m-%Y')}")

                point_8000 = get_threshold_crossing(forecast_after_actual, 8000)
                if point_8000 is not None:
                    add_unique_scatter(fig, point_8000['ds'], point_8000['yhat'], "Close to maintenance", "blue")
                    warnings_list.append(f"\u26A0\uFE0F Close to Maintenance date: {point_8000['ds'].strftime('%d-%m-%Y')}")

            fig.update_layout(
                title=f"Forecast for {selected_parameter}",
                xaxis_title="Date",
                yaxis_title=selected_parameter,
                legend_title="Legend",
                template="plotly_white"
            )

            # Check if all values in old_data and forecast_after_actual are zero
            all_zero = False
            try:
                all_zero = (old_data['yhat'].fillna(0).eq(0).all() and forecast_after_actual['yhat'].fillna(0).eq(0).all())
            except Exception:
                all_zero = False

            if all_zero:
                warning_text = "Invalid Data!"
            else:
                warning_text = html.Ul([html.Li(w) for w in warnings_list]) if warnings_list else "No Maintenance Required"

            updated_data = updated_data.rename(columns={'ds': 'date', 'yhat': 'predicted values'})
            updated_data['date'] = updated_data['date'].dt.strftime('%d-%m-%Y %H:%M')

            return fig, updated_data.to_dict('records'), warning_text

        else:
            return {"data": [], "layout": {"title": "Invalid model structure"}}, [], "Invalid model"

    except Exception as e:
        print(f"❌ Error during forecasting: {e}")
        return {"data": [], "layout": {"title": "Error occurred"}}, [], f"Error: {str(e)}"

@app.callback(
    Output("download-dataframe-xlsx", "data", allow_duplicate=True),
    Input("download-button", "n_clicks"),
    State("updated-data-table", "data"),
    State("company-dropdown", "value"),
    State("unit-dropdown", "value"),
    State("parameter-dropdown", "value"),
    prevent_initial_call=True,
)
def download_excel(n_clicks, table_data, company, unit, parameter):
    if ctx.triggered_id != "download-button" or not table_data:
        return dash.no_update

    print("\n Trigerred download.....")
    import io
    import openpyxl
    from openpyxl.styles import Font

    df = pd.DataFrame(table_data)
    df = df[['date', 'predicted values']]
    close_maint, req_maint = get_maintenance_dates(df, parameter, value_col='predicted values', date_col='date')
    def meta_val(val):
        if val is None or val == '' or pd.isna(val):
            return 'NA'
        return val
    meta = [
        ["Company", meta_val(company)],
        ["Unit", meta_val(unit)],
        ["Parameter", meta_val(parameter)],
        ["Close to Maintenance Date", close_maint],
        ["Maintenance Required Date", req_maint],
        [],  # Blank row before table
    ]

    # Create dynamic filename
    safe_company = str(company).replace(' ', '_') if company else 'Company'
    safe_unit = str(unit).replace(' ', '_') if unit else 'Unit'
    safe_parameter = str(parameter).replace(' ', '_') if parameter else 'Parameter'
    filename = f"Forecast_{safe_company}_{safe_unit}_{safe_parameter}.xlsx"

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        pd.DataFrame(meta).to_excel(writer, index=False, header=False, sheet_name="Forecast")
        df.to_excel(writer, index=False, sheet_name="Forecast", startrow=len(meta))
    output.seek(0)
    wb = openpyxl.load_workbook(output)
    ws = wb["Forecast"]
    for row in range(1, 6):  # 5 metadata rows
        cell = ws.cell(row=row, column=1)
        cell.font = Font(bold=True)
    output2 = io.BytesIO()
    wb.save(output2)
    output2.seek(0)
    return dcc.send_bytes(output2.read(), filename)

@app.callback(
    Output("download-agg-xlsx", "data"),
    Output("loading-output-agg", "children"),
    Input("download-agg-btn", "n_clicks"),
    prevent_initial_call=True,
)
def download_aggregated_report_combined(n_clicks):
    try:
        GCS_BUCKET_NAME = "cems-models"
        GCS_REPORT_PATH = "report/aggregated_report.xlsx"

        storage_client = storage.Client()
        bucket = storage_client.bucket(GCS_BUCKET_NAME)
        blob = bucket.blob(GCS_REPORT_PATH)

        if not blob.exists():
            print(f"❌ Report file not found at: {GCS_REPORT_PATH}")
            return dash.no_update, "Report not found in GCS."

        with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as temp_file:
            blob.download_to_filename(temp_file.name)
            temp_file_path = temp_file.name

        return dcc.send_file(temp_file_path, filename="aggregated_report.xlsx"), ""


    except Exception as e:
        print(f"❌ Error fetching report from GCS: {e}")
        return dash.no_update, f"Error fetching report: {e}"

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 8082))
    print(f"CEMS Forecasting app is running")
    app.run(host='0.0.0.0', port=port)
