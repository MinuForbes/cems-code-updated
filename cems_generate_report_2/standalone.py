import os
import pandas as pd
import joblib
from datetime import datetime
from google.cloud import storage
import tempfile

GCS_BUCKET_NAME = "cems-models"
SUMMARY_CSV_GCS_PATH = "gs://cems-models/models/model_training_summary.csv"

def download_csv_from_gcs(gcs_path):
    storage_client = storage.Client()
    bucket_name, blob_path = gcs_path.replace("gs://", "").split("/", 1)
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(blob_path)

    if not blob.exists():
        print(f"❌ GCS blob does not exist: {gcs_path}")
        return None

    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".csv")
    blob.download_to_filename(temp_file.name)
    print(f"✅ Downloaded CSV from GCS to: {temp_file.name}")
    return temp_file.name

def download_model_from_gcs(model_filename, bucket_name=GCS_BUCKET_NAME):
    storage_client = storage.Client()
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(f"models/{model_filename}")
    if not blob.exists():
        return None
    temp_dir = tempfile.mkdtemp()
    local_model_path = os.path.join(temp_dir, model_filename)
    blob.download_to_filename(local_model_path)
    return local_model_path

def upload_to_gcs(local_path, bucket_name, destination_blob_name):
    storage_client = storage.Client()
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(destination_blob_name)
    blob.upload_from_filename(local_path)
    print(f"✅ Uploaded report to GCS: gs://{bucket_name}/{destination_blob_name}")

def fmt_date(val, all_zero=False):
    if all_zero:
        return "Invalid data!"
    if pd.isnull(val) or val is pd.NaT:
        return "No maintenance required"
    try:
        return pd.to_datetime(val).strftime('%d-%m-%Y')
    except Exception:
        return "No maintenance required"

def safe_str(x):
    if pd.isnull(x) or x is None or str(x).strip().lower() in ['nan', 'nat', '']:
        return "No maintenance required"
    return str(x)

def generate_aggregated_forecast_excel():
    summary_csv_path = download_csv_from_gcs(SUMMARY_CSV_GCS_PATH)
    if not summary_csv_path or not os.path.exists(summary_csv_path):
        print(f"❌ CSV file not found at: {SUMMARY_CSV_GCS_PATH}")
        return None

    final_df = pd.read_csv(summary_csv_path)
    all_results = []

    for idx, row in final_df.iterrows():
        company, unit, parameter, model_file = row['company'], row['unit'], row['parameter'], row['model_file']
        local_model_path = download_model_from_gcs(model_file)

        if not local_model_path or not os.path.exists(local_model_path):
            print(f"❌ Model not found: {model_file}")
            continue

        try:
            model = joblib.load(local_model_path)
            print(f"✅ Loaded model: {model_file}")
        except Exception as e:
            print(f"❌ Error loading model {model_file}: {e}")
            continue

        if hasattr(model, "make_future_dataframe"):
            try:
                future = model.make_future_dataframe(periods=365 * 24, freq='H')
                future['ds'] = pd.to_datetime(future['ds'], errors='coerce')
                future = future.dropna(subset=['ds'])

                try:
                    forecast = model.predict(future)
                except Exception as e:
                    print(f"❌ Forecast failed for {model_file}: {e}")
                    continue

                if forecast.empty or 'ds' not in forecast.columns or 'yhat' not in forecast.columns:
                    print(f"⚠️ Forecast format invalid for {model_file}")
                    continue

                forecast['yhat'] = forecast['yhat'].apply(lambda x: max(x, 0))
                forecast['company'], forecast['unit'], forecast['parameter'], forecast['model_file'] = company, unit, parameter, model_file
                all_results.append(forecast[['company', 'unit', 'parameter', 'model_file', 'ds', 'yhat']])

            except Exception as e:
                print(f"⚠️ Forecast generation failed for {model_file}: {e}")
                continue
        else:
            print(f"⚠️ Model {model_file} does not support Prophet methods.")
            continue

    if not all_results:
        print("⚠️ No forecast results found.")
        return None

    result_df = pd.concat(all_results, ignore_index=True)
    result_df.rename(columns={'ds': 'date', 'yhat': 'predicted_value'}, inplace=True)

    # Maintenance forecast logic
    agg_rows = []
    for (company, unit, parameter), group in result_df.groupby(['company', 'unit', 'parameter']):
        group = group.sort_values('date')
        model_file = group['model_file'].iloc[0]
        last_actual_timestamp = None

        try:
            local_model_path = download_model_from_gcs(model_file) if model_file else None
            if local_model_path and os.path.exists(local_model_path):
                model = joblib.load(local_model_path)
                df_temp = model.make_future_dataframe(periods=0)
                df_actual = model.predict(df_temp)
                last_actual_timestamp = pd.to_datetime(df_actual['ds']).max()
        except Exception:
            last_actual_timestamp = None

        group['date'] = pd.to_datetime(group['date'])
        future_group = group[group['date'] > last_actual_timestamp] if last_actual_timestamp is not None else group

        # Check for all zero data
        all_zero = future_group['predicted_value'].fillna(0).eq(0).all()

        # Threshold logic
        if parameter in ['Choking (%)', 'Opacity (%)']:
            req_series = future_group[future_group['predicted_value'] > 100]['date']
            close_series = future_group[future_group['predicted_value'] > 90]['date']
        elif parameter in ['Pressure', 'Detector1', 'Detector2', 'Detector3', 'Detector4', 'Detector5', 'Dust_Detector1', 'Dust_Detector2']:
            req_series = future_group[future_group['predicted_value'] < 7000]['date']
            close_series = future_group[future_group['predicted_value'] < 8000]['date']
        else:
            req_series = pd.Series([], dtype='datetime64[ns]')
            close_series = pd.Series([], dtype='datetime64[ns]')

        req_maint = req_series.min() if not req_series.empty else pd.NaT
        close_maint = close_series.min() if not close_series.empty else pd.NaT

        agg_rows.append({
            "Company": company,
            "Unit": unit,
            "Parameter": parameter,
            "Close to Maintenance Date": fmt_date(close_maint, all_zero),
            "Maintenance Required Date": fmt_date(req_maint, all_zero)
        })

    agg_df = pd.DataFrame(agg_rows)
    agg_df = agg_df[["Company", "Unit", "Parameter", "Close to Maintenance Date", "Maintenance Required Date"]]

    # Ensure all values are strings and blanks are replaced with 'NA'
    agg_df = agg_df.applymap(safe_str)

    # Save locally
    local_output_path = os.path.join(tempfile.mkdtemp(), "aggregated_report.xlsx")

    agg_df.to_excel(local_output_path, index=False)
    print(f"✅ Local report generated at: {local_output_path}")

    gcs_output_path = "report/aggregated_report.xlsx"
    upload_to_gcs(local_output_path, GCS_BUCKET_NAME, gcs_output_path)

    return f"gs://{GCS_BUCKET_NAME}/{gcs_output_path}"

if __name__ == "__main__":
    result = generate_aggregated_forecast_excel()
    print("✅ Report available at:", result)
