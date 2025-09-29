import os
import io
import re
import pandas as pd
from datetime import datetime, timedelta
from google.cloud import storage
from Eversense4_API_2 import Eversense4_API
import time

start_time = time.time()

# GCS CONFIG
bucket_name = "cems-models"
gcs_folder = "train_data_test1"   

# API CONFIG
apiObj = Eversense4_API(host="https://eversense.forbesmarshall.com")
apiObj.login("pgautam@forbesmarshall.com", "Hellogautam2002")

customers = {
    "Gujrat Ambuja Exports Ltd, Unit-Chalisgaon": "1ec6f670-5408-11ec-b97d-edca1803971b",
    "Adani Power Ltd, Kawai, Rajasthan": "7f4f9270-9b34-11ee-a7f0-dd40dc604920",
    "Deepak Fertilizers and Petrochemicals Corp. Ltd": "809c0620-e349-11ed-9742-094c417fc5a8",
    "ADANI INFRASTRUCTURE MANAGEMENT SERVICES LTD-UDUPI THERMAL POWER PLANT": "4f3480e0-7faf-11ef-86e7-37d0c282ce48",
    "Balaji Amines Ltd. Unit-IV": "4fd55351-459c-11ef-a464-315ec8f5d453",
    "Cohizon Life Sciences Ltd (Sajjan India)": "df50eec0-cd59-11ed-b377-51cc1d0f2ed2",
    "Balaji Amines": "0ed09440-7733-11eb-91b6-591b88941a4b",
    "Balaji Amines Ltd. Unit-I": "628dd8e0-0f35-11ed-ab1e-ab25eca16941",
    "GSECL, GANDINAGAR": "19cab610-2b99-11ee-b1bd-d337304025bb",
    "MSPGCL Parli": "1c72a590-7ff6-11eb-91b6-591b88941a4b",
    "Westrock India Pvt Ltd-Morai Unit": "0477c0a0-a526-11ec-ab1e-ab25eca16941",
    "Adhunik Power & Natural Resources Ltd": "bff190f0-816d-11eb-91b6-591b88941a4b",
}

keys = [
    "S002G1F79", "S002G1F7D", "G1_Detector1", "G1_Detector2", "G1_Detector3",
    "G1_Detector4", "G1_Detector5", "S002G1F7C", "S001D1F18", "D1_DT1", "D1_DT2"
]

# TIME RANGE
end = datetime.utcnow()
start = end - timedelta(days=15)

# GCS CLIENT
storage_client = storage.Client()

def download_parquet_from_gcs(blob_name: str):
    """Download parquet file from GCS into a Pandas DataFrame."""
    try:
        bucket = storage_client.bucket(bucket_name)
        blob = bucket.blob(blob_name)
        if not blob.exists():
            return None
        data = blob.download_as_bytes()
        return pd.read_parquet(io.BytesIO(data))
    except Exception as e:
        print(f"\tError downloading {blob_name} from GCS: {e}")
        return None

def upload_parquet_to_gcs(df: pd.DataFrame, blob_name: str):
    """Upload DataFrame as parquet to GCS."""
    try:
        bucket = storage_client.bucket(bucket_name)
        blob = bucket.blob(blob_name)
        buffer = io.BytesIO()
        df.to_parquet(buffer, engine="pyarrow", index=False)
        buffer.seek(0)
        blob.upload_from_file(buffer, content_type="application/octet-stream")
        print(f"\tUploaded updated parquet to GCS: {blob_name}")
    except Exception as e:
        print(f"\tError uploading {blob_name} to GCS: {e}")
        raise

def clean_and_validate(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure no duplicates and sorted by timestamp."""
    if "ts" in df.columns:
        # de-dup by timestamp primarily
        df = df.drop_duplicates(subset=["ts"]).sort_values(by="ts").reset_index(drop=True)
    else:
        print("\tWarning: No 'ts' column found for validation.")
    return df

date_suffix_re = re.compile(r"_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.parquet$")

def _parse_end_date_from_blobname(name: str):
    """Try to parse (start_date, end_date) from '..._YYYY-MM-DD_YYYY-MM-DD.parquet'."""
    m = date_suffix_re.search(name)
    if not m:
        return None, None
    try:
        sd = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        ed = datetime.strptime(m.group(2), "%Y-%m-%d").date()
        return sd, ed
    except Exception:
        return None, None

def find_existing_parquet(customer_name: str, device_name: str):
    """
    Find the existing parquet for a device by prefix:
    {gcs_folder}/{customer_name}_{device_name}_
    Keep names exactly as-is (no replacing spaces/commas).
    If multiple exist, choose the one with the latest end-date.
    """
    bucket = storage_client.bucket(bucket_name)
    prefix = f"{gcs_folder}/{customer_name}_{device_name}_"
    blobs_iter = bucket.list_blobs(prefix=prefix)

    blobs = list(blobs_iter)
    if not blobs:
        print(f"\tNo existing parquet file found for {customer_name} - {device_name}")
        return None, None

    # Choose the blob with the latest end date parsed from the name
    best_blob = None
    best_end_date = None
    for b in blobs:
        _, ed = _parse_end_date_from_blobname(b.name)
        if ed is None:
            continue
        if best_end_date is None or ed > best_end_date:
            best_end_date = ed
            best_blob = b

    if best_blob is None:
        # Fallback: just pick the first one returned
        best_blob = blobs[0]

    print(f"\tFound existing parquet in GCS: {best_blob.name}")
    return best_blob.name, download_parquet_from_gcs(best_blob.name)

def save_updated_parquet(df: pd.DataFrame, customer_name: str, device_name: str) -> str:
    """
    Save with exact names preserved:
    {gcs_folder}/{customer_name}_{device_name}_{startDate}_{endDate}.parquet
    """
    if "ts" not in df.columns or df.empty:
        raise ValueError("DataFrame must have non-empty 'ts' to save parquet.")

    start_date_str = pd.to_datetime(df["ts"].min()).strftime("%Y-%m-%d")
    end_date_str   = pd.to_datetime(df["ts"].max()).strftime("%Y-%m-%d")
    blob_name = f"{gcs_folder}/{customer_name}_{device_name}_{start_date_str}_{end_date_str}.parquet"
    upload_parquet_to_gcs(df, blob_name)
    return blob_name

print(f"Fetching latest 15 days data: {start} to {end}")
all_dfs = []

for customer_name, customer_id in customers.items():
    print(f"Processing data for customer: {customer_name} (ID: {customer_id})")
    i = 1
    devices = apiObj.getCustomerDevices(customer_id)["data"]
    print(f"\tNo. of devices: {len(devices)}")

    try:
        for device in devices:
            deviceId = device["id"]["id"]
            deviceName = device["name"]
            print(f"\tFetching data for device {i} : {deviceName}")

            # Fetch latest 15 days
            values = apiObj.getDeviceDataValues(
                deviceId,
                keys,
                startTS=int(start.timestamp() * 1000),
                endTS=int(end.timestamp() * 1000),
                interval=60000,
                limit=500000
            )
            df_new = apiObj.processData(values=values)

            if df_new is None or df_new.empty:
                print(f"\tSkipping {deviceName} - empty DataFrame")
                i += 1
                continue

            # Ensure ts is datetime
            if "ts" in df_new.columns and pd.api.types.is_integer_dtype(df_new["ts"]):
                df_new["ts"] = pd.to_datetime(df_new["ts"], unit="ms")

            # Preserve names as-is in the data
            df_new.insert(0, "Company Name", customer_name)
            df_new.insert(1, "Device Name", deviceName)

            # Find existing parquet for this device (by exact names)
            existing_blob_name, df_existing = find_existing_parquet(customer_name, deviceName)

            # Ensure ts is datetime in existing DF too
            if df_existing is not None and "ts" in df_existing.columns and pd.api.types.is_integer_dtype(df_existing["ts"]):
                df_existing["ts"] = pd.to_datetime(df_existing["ts"], unit="ms")

            # Merge
            if df_existing is not None:
                df_combined = pd.concat([df_existing, df_new], ignore_index=True)
            else:
                df_combined = df_new

            # Keep only last 2 years, clean/validate
            cutoff_date = end - timedelta(days=730)
            if "ts" in df_combined.columns:
                df_combined = df_combined[df_combined["ts"] >= cutoff_date]

            df_combined = clean_and_validate(df_combined)

            # Save new parquet; if success, delete old
            new_blob_name = save_updated_parquet(df_combined, customer_name, deviceName)

            if existing_blob_name and existing_blob_name != new_blob_name:
                try:
                    bucket = storage_client.bucket(bucket_name)
                    bucket.blob(existing_blob_name).delete()
                    print(f"\tDeleted old parquet: {existing_blob_name}")
                except Exception as de:
                    print(f"\tWarning: could not delete old parquet {existing_blob_name}: {de}")

            all_dfs.append(df_combined)
            i += 1
            time.sleep(1)
            print(f"\tData for device {deviceName} processed successfully.")

    except Exception as e:
        print("Exception while fetching device data for - ", deviceName, ":::", e)

    time.sleep(2)

# Merge for downstream usage if needed
if all_dfs:
    final_df = pd.concat(all_dfs, ignore_index=True)
    print(f"Final merged DataFrame shape: {final_df.shape}")
    
    # Print industry + device name, total number of devices
    summary = (
        final_df.groupby("Company Name")["Device Name"]
        .agg(['nunique', lambda x: ', '.join(sorted(set(x)))])
        .reset_index()
        .rename(columns={'nunique': 'Device Count', '<lambda_0>': 'Devices'})
    )
    print("\nDevice Summary by Company:\n")
    print(summary.to_string(index=False))

    # Total number of devices across all companies
    total_devices = final_df["Device Name"].nunique()
    print(f"\nTotal number of unique devices across all companies: {total_devices}")

    # Download existing merged_train_data.parquet from GCS
    existing_merged_blob = f"{gcs_folder}/merged_train_data.parquet"
    df_existing_merged = download_parquet_from_gcs(existing_merged_blob)

    if df_existing_merged is not None and not df_existing_merged.empty:
        # Concatenate old and new merged data
        combined_final_df = pd.concat([df_existing_merged, final_df], ignore_index=True)
        # Drop duplicates based on key columns
        combined_final_df = combined_final_df.drop_duplicates(subset=["Company Name", "Device Name", "ts"])
        print(f"Combined merged DataFrame shape (old + new): {combined_final_df.shape}")
    else:
        combined_final_df = final_df

    # Upload combined data to GCS
    upload_parquet_to_gcs(combined_final_df, existing_merged_blob)

else:
    print("No data available to merge.")

end_time = time.time()  # Add at the very end of your script
print(f"Total execution time: {end_time - start_time:.2f} seconds")