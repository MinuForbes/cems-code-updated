from prophet import Prophet
from datetime import datetime
from io import BytesIO
from google.cloud import storage  # GCP Storage
from bayes_opt import BayesianOptimization
from sklearn.metrics import mean_absolute_percentage_error
import gc
import re
import pandas as pd
import os
import time
import logging
import joblib
import warnings as wr
from concurrent.futures import ThreadPoolExecutor, as_completed
import sqlite3
from google.cloud import storage


logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
logging.getLogger("prophet").setLevel(logging.WARNING)
logging.getLogger("bayes_opt").setLevel(logging.WARNING)

wr.filterwarnings("ignore")

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)

bo_init = 3
bo_iter = 10

BUCKET_NAME = "cems-models"
GCS_LIVE_DATA_FOLDER = "train_data_test1_3Industries"
GCS_MODELS_FOLDER = "models_test1_3Industries"

def upload_model_to_gcs(model, filename):
    client = storage.Client()
    bucket = client.bucket(BUCKET_NAME)
    blob = bucket.blob(f"{GCS_MODELS_FOLDER}/{filename}")

    buffer = BytesIO()
    joblib.dump(model, buffer)
    buffer.seek(0)

    blob.upload_from_file(buffer, content_type="application/octet-stream")
    logging.info(f"✅ Uploaded to gs://{BUCKET_NAME}/{GCS_MODELS_FOLDER}/{filename}")

def upload_summary_to_sqlite(df, db_filename="training_summary.db", table_name="training_summary"):
    
    # 1️⃣ Create local SQLite database and connect
    conn = sqlite3.connect(db_filename)
    cursor = conn.cursor()

    # 2️⃣ Create table (if not exists) dynamically based on DataFrame columns
    columns_with_types = ", ".join([f"'{col}' TEXT" for col in df.columns])
    create_table_query = f"CREATE TABLE IF NOT EXISTS {table_name} ({columns_with_types});"
    cursor.execute(create_table_query)

    # 3️⃣ Insert DataFrame into the table (replace existing data)
    df.to_sql(table_name, conn, if_exists="replace", index=False)

    # 4️⃣ Close connection
    conn.close()
    logging.info(f"✅ SQLite DB '{db_filename}' created with table '{table_name}'")

    # 5️⃣ Upload SQLite DB to GCS
    client = storage.Client()
    bucket = client.bucket(BUCKET_NAME)
    blob = bucket.blob(f"{GCS_MODELS_FOLDER}/{db_filename}")

    with open(db_filename, "rb") as f:
        blob.upload_from_file(f, content_type="application/octet-stream")
    logging.info(f"✅ Uploaded SQLite DB to gs://{BUCKET_NAME}/{GCS_MODELS_FOLDER}/{db_filename}")
   
    
def timestamp_conversion_cleaning_cols(temp):
    logging.info('Module 1: Converting Timestamp and cleaning columns...')
    logging.debug(temp.head(10).to_string())
    column_mapping = {
        'S002G1F79': 'Pressure',
        'G1_Detector1': 'Detector1',
        'G1_Detector2': 'Detector2',
        'G1_Detector3': 'Detector3',
        'G1_Detector4': 'Detector4',
        'G1_Detector5': 'Detector5',
        'S002G1F7C': 'Choking (%)',
        'S001D1F18': 'Opacity (%)',
        'D1_DT1': 'Dust_Detector1',
        'D1_DT2': 'Dust_Detector2',
        'D2_Dt1': 'Dust_Detector1',
        'D2_Dt2': 'Dust_Detector2',
    }
    temp.rename(columns=column_mapping, inplace=True)
    columns_to_remove = ["S002G1F7D", "Opacity Normalized", "Pressure x Opacity", "ts", "index","Device_ID","Customer"]
    temp = temp.drop(columns=[col for col in columns_to_remove if col in temp.columns])
    logging.info('Columns: ' + str(temp.columns.tolist()))
    logging.debug('Cleaning completed. Remaining columns:\n' + temp.head(10).to_string())
    return temp

def outlier_removal(temp):
    logging.info('Module 2: Outlier removal...')
    logging.debug(temp.head(10).to_string())
    temp = temp.copy()
    if len(temp) < 10:
        return temp
    logging.info('Columns: ' + str(temp.columns.tolist()))
    columns_to_interpolate = ['Pressure','Choking (%)','Detector1', 'Detector2', 'Detector3',
                              'Detector4', 'Detector5', 'Opacity (%)',
                              'Dust_Detector1', 'Dust_Detector2']
    existing_columns = [col for col in columns_to_interpolate if col in temp.columns]
    if existing_columns:
        for col in existing_columns:
            temp[col] = pd.to_numeric(temp[col], errors='coerce')
        temp = temp.dropna(subset=existing_columns)
        Q1 = temp[existing_columns].quantile(0.25)
        Q3 = temp[existing_columns].quantile(0.75)
        IQR = Q3 - Q1
        lower_bound = Q1 - 1.5 * IQR
        upper_bound = Q3 + 1.5 * IQR
        mask = ~((temp[existing_columns] < lower_bound) | (temp[existing_columns] > upper_bound)).any(axis=1)
        temp = temp[mask].reset_index(drop=True)
        logging.info('Outlier removal completed. Remaining data:')
        logging.debug(temp.head(20).to_string())
    return temp

def interpolation(temp1):
    logging.info('Module 3: Interpolation...')
    logging.debug(temp1.head(10).to_string())
    if 'Timestamp' not in temp1.columns:
        logging.warning("No data available for this specific unit in this particular industry. Please select a different option.")
        return temp1  
    temp1.set_index('Timestamp', inplace=True)
    columns_to_interpolate = ['Pressure', 'Choking (%)', 'Detector1', 'Detector2', 'Detector3',
                              'Detector4', 'Detector5', 'Opacity (%)',
                              'Dust_Detector1', 'Dust_Detector2']
    existing_columns = [col for col in columns_to_interpolate if col in temp1.columns]
    if not existing_columns:
        logging.warning("No columns found for interpolation.")
        temp1.reset_index(inplace=True)  
        return temp1
    temp1[existing_columns] = temp1[existing_columns].apply(pd.to_numeric, errors='coerce')
    temp1[existing_columns] = temp1[existing_columns].interpolate(method='time')
    temp1[existing_columns] = temp1[existing_columns].interpolate(method='linear', limit_direction='forward')
    temp1[existing_columns] = temp1[existing_columns].interpolate(method='linear', limit_direction='backward')
    temp1.reset_index(inplace=True)
    logging.debug(temp1.head(10).to_string())
    return temp1

def load_or_create_final_df():
    client = storage.Client()
    bucket = client.bucket(BUCKET_NAME)
    parquet_blob = bucket.blob(f"{GCS_LIVE_DATA_FOLDER}/merged_train_data.parquet")
    buffer = BytesIO()
    parquet_blob.download_to_file(buffer)
    buffer.seek(0)
    df = pd.read_parquet(buffer, engine="pyarrow")
    logging.info(f"✅ Loaded final_df from GCS with shape {df.shape}")
    summary = (
        df.groupby("Company Name")["Device Name"]
        .agg(['nunique', lambda x: ', '.join(sorted(set(x)))])
        .reset_index()
        .rename(columns={'nunique': 'Device Count', '<lambda_0>': 'Devices'})
    )
    total_devices = df["Device Name"].nunique()
    logging.info("\nDevice Summary by Company:\n" + summary.to_string(index=False))
    logging.info(f"Total number of unique devices across all companies: {total_devices}")
    return df

def train_single_model(company, unit, parameter, device_df):
    logging.info(f"Starting training: {company} | {unit} | {parameter}")
    try:
        if parameter not in device_df.columns:
            return {
                "company": company,
                "unit": unit,
                "parameter": parameter,
                "model_file": None,
                "data_points": None,
                "status": f"skipped: '{parameter}' not in columns"
            }
        data = device_df[["Timestamp", parameter]].copy()
        data.columns = ["ds", "y"]
        data = data.dropna()
        data_points = len(data)
        if data_points < 10:
            status = "skipped"
            model_file = None
            logging.info(f"Skipped {company} | {unit} | {parameter}: Only {data_points} valid data points")
        else:
            def prophet_mape(changepoint_prior_scale, changepoint_range, n_changepoints, fourier_order):
                if data.shape[0] < 2:
                    return float("inf")
                try:
                    model = Prophet(
                        changepoint_prior_scale=changepoint_prior_scale,
                        changepoint_range=changepoint_range,
                        n_changepoints=int(n_changepoints),
                        seasonality_mode="multiplicative",
                    )
                    model.add_seasonality(name="hourly", period=24, fourier_order=int(fourier_order))
                    model.fit(data)
                    forecast = model.predict(data)
                    mape = mean_absolute_percentage_error(data["y"], forecast["yhat"])
                    return -mape
                except Exception:
                    return float("inf")

            pbounds = {
                "changepoint_prior_scale": (0.001, 0.5),
                "changepoint_range": (0.8, 0.95),
                "n_changepoints": (10, 100),
                "fourier_order": (5, 20),
            }

            optimizer = BayesianOptimization(f=prophet_mape, pbounds=pbounds, random_state=42)
            optimizer.maximize(init_points=bo_init, n_iter=bo_iter)
            best_params = optimizer.max["params"]

            final_model = Prophet(
                changepoint_prior_scale=best_params["changepoint_prior_scale"],
                changepoint_range=best_params["changepoint_range"],
                n_changepoints=int(best_params["n_changepoints"]),
                seasonality_mode="multiplicative",
            )
            final_model.add_seasonality(name="hourly", period=24, fourier_order=int(best_params["fourier_order"]))
            final_model.fit(data)

            model_file = f"models_prophet_{company}_{unit}_{parameter}.joblib"
            upload_model_to_gcs(final_model, model_file)
            status = "success"
            del final_model
            gc.collect()
            logging.info(f"Finished training: {company} | {unit} | {parameter} | Status: {status}")

        return {
            "company": company,
            "unit": unit,
            "parameter": parameter,
            "model_file": model_file if data_points >= 10 else None,
            "data_points": data_points,
            "status": status if data_points >= 10 else "skipped"
        }

    except Exception as e:
        logging.error(f"Error training {company}-{unit}-{parameter}: {e}")
        return {
            "company": company,
            "unit": unit,
            "parameter": parameter,
            "model_file": None,
            "data_points": None,
            "status": f"error: {e}"
        }

def train_and_upload_models(final_df):
    training_summary = []
    companies = final_df["Company Name"].unique()
    tasks = []
    for company in companies:
        company_df = final_df[final_df["Company Name"] == company]
        units = company_df["Device Name"].unique()
        for unit in units:
            # --- Per-device preprocessing ---
            device_df = company_df[company_df["Device Name"] == unit].copy()
            if device_df.empty:
                continue
            device_df = timestamp_conversion_cleaning_cols(device_df)
            device_df = outlier_removal(device_df)
            device_df = interpolation(device_df)
            if "Timestamp" in device_df.columns:
                device_df["Timestamp"] = pd.to_datetime(device_df["Timestamp"])
                for col in device_df.columns:
                    if col != "Timestamp":
                        device_df[col] = pd.to_numeric(device_df[col], errors="coerce")
                device_df = (
                    device_df.set_index("Timestamp")
                             .resample("1H")
                             .mean()
                             .reset_index()
                )
            if device_df.empty:
                continue
            # --- Dynamic parameter selection ---
            parameters = [col for col in device_df.columns if col not in ["Timestamp"] and pd.api.types.is_numeric_dtype(device_df[col])]
            for parameter in parameters:
                tasks.append((company, unit, parameter, device_df))

    with ThreadPoolExecutor(max_workers=8) as executor:
        future_to_task = {executor.submit(train_single_model, *task): task for task in tasks}
        for future in as_completed(future_to_task):
            result = future.result()
            training_summary.append(result)

    return pd.DataFrame(training_summary)

if __name__ == "__main__":
    start_time = time.time()
    logging.info("📦 Loading or creating final_df")
    final_df = load_or_create_final_df()

    logging.info("🚀 Training models")
    summary_df = train_and_upload_models(final_df)

    logging.info("✅ Training complete")
    logging.info(summary_df.to_string(index=False))
    logging.info(f"Total number of rows in training_summary: {len(summary_df)}")
    
    upload_summary_to_sqlite(summary_df, db_filename="training_summary.db")

    logging.info("✅ Uploaded training_summary.csv to GCS")

    end_time = time.time()
    logging.info(f"Total execution time: {end_time - start_time:.2f} seconds")