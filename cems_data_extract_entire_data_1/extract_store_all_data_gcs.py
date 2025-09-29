from Eversense4_API_2 import Eversense4_API
import pandas as pd
from datetime import datetime
from dateutil.relativedelta import relativedelta
import time
import os
import re

from google.cloud import storage

def upload_to_gcs(local_path, bucket_name, gcs_path):
    client = storage.Client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob(gcs_path)
    blob.upload_from_filename(local_path)
    print(f"\t☁️ Uploaded to gs://{bucket_name}/{gcs_path}")

# def sanitize_filename(name):
#     return re.sub(r'[^\w\-_\. ]', '_', name)

# Start timing
start_time = time.time()

# Initialize API
apiObj = Eversense4_API(host="https://eversense.forbesmarshall.com")
apiObj.login("pgautam@forbesmarshall.com", "Hellogautam2002")



# Customers
# For 12 Industries - approx 1 hour
customers = {
    "Adani Power Ltd, Kawai, Rajasthan": "7f4f9270-9b34-11ee-a7f0-dd40dc604920",
    "Deepak Fertilizers and Petrochemicals Corp. Ltd": "809c0620-e349-11ed-9742-094c417fc5a8",
    "ADANI INFRASTRUCTURE MANAGEMENT SERVICES LTD-UDUPI THERMAL POWER PLANT": "4f3480e0-7faf-11ef-86e7-37d0c282ce48",
    "Balaji Amines": "0ed09440-7733-11eb-91b6-591b88941a4b",
    "GSECL, GANDINAGAR": "19cab610-2b99-11ee-b1bd-d337304025bb",
    "Gujrat Ambuja Exports Ltd, Unit-Chalisgaon": "1ec6f670-5408-11ec-b97d-edca1803971b",
    "Westrock India Pvt Ltd-Morai Unit": "0477c0a0-a526-11ec-ab1e-ab25eca16941",
    "MSPGCL Parli": "1c72a590-7ff6-11eb-91b6-591b88941a4b",
    "Adhunik Power & Natural Resources Ltd": "bff190f0-816d-11eb-91b6-591b88941a4b",
    "Balaji Amines Ltd. Unit-IV": "4fd55351-459c-11ef-a464-315ec8f5d453",
    "Balaji Amines Ltd. Unit-I": "628dd8e0-0f35-11ed-ab1e-ab25eca16941",
    "Cohizon Life Sciences Ltd (Sajjan India)": "df50eec0-cd59-11ed-b377-51cc1d0f2ed2",
}

# Ensure the output directory exists
# Telemetry keys
keys = ['S002G1F79', 'S002G1F7D', 'G1_Detector1', 'G1_Detector2', 'G1_Detector3', 'G1_Detector4',
        'G1_Detector5', 'S002G1F7C', 'S001D1F18', 'D1_DT1', 'D1_DT2']

# Define date range
end = datetime.now()
start = end - relativedelta(years=2)

bucket_name = "cems-models"  # <-- Set your GCS bucket name here
gcs_folder = "models_test1"

# Iterate through each customer
for customer_name, customer_id in customers.items():
    print(f"[{datetime.now()}] Processing customer: {customer_name}")
    # safe_customer = sanitize_filename(customer_name)

    try:
        devices = apiObj.getCustomerDevices(customer_id)['data']
        print(f"\tDevices found: {len(devices)}")

        for i, device in enumerate(devices, start=1):
            device_id = device['id']['id']
            device_name = device['name']
            # safe_device = sanitize_filename(device_name)
            folder_path = f"{customer_name}_{device_name}"
            os.makedirs(folder_path, exist_ok=True)

            print(f"\t[{datetime.now()}] Device {i}: {device_name}")

            chunk_start = start
            chunk_end = chunk_start + relativedelta(months=1)
            chunk_count = 1
            chunk_files = []

            while chunk_start < end:
                start_ts = int(chunk_start.timestamp() * 1000)
                end_ts = int(min(chunk_end, end).timestamp() * 1000)

                print(f"\t\tFetching chunk {chunk_count}: {chunk_start.date()} to {min(chunk_end, end).date()}")

                try:
                    values = apiObj.getDeviceDataValues(
                        device_id, keys,
                        startTS=start_ts,
                        endTS=end_ts,
                        interval=60000,
                        limit=500000
                    )
                    df = apiObj.processData(values=values)

                    if df is not None and not df.empty:
                        df.insert(0, 'Company Name', customer_name)
                        df.insert(1, 'Device Name', device_name)

                        if df.index.name == "Timestamp":
                            if "Timestamp" in df.columns:
                                df.drop(columns=["Timestamp"], inplace=True)
                            df = df.reset_index()

                        chunk_file = f"{folder_path}/{customer_name}_{device_name}_{chunk_start.date()}_{min(chunk_end, end).date()}.parquet"
                        df.to_parquet(chunk_file, engine='pyarrow')
                        chunk_files.append(chunk_file)
                        print(f"\t\tSaved to {chunk_file}")
                    else:
                        print(f"\t\tNo data for chunk {chunk_count} — skipping chunk.")

                except Exception as e:
                    print(f"\t\tError in chunk {chunk_count}: {e}")
                    print(f"\t\tSkipping device {device_name} due to error.")
                    break  # move to next device

                chunk_start = chunk_end
                chunk_end = chunk_start + relativedelta(months=1)
                chunk_count += 1

            # Merge chunk files
            if chunk_files:
                try:
                    dfs = [pd.read_parquet(f) for f in chunk_files]
                    final_df = pd.concat(dfs).sort_values(by="Timestamp")
                    final_start = pd.to_datetime(final_df["Timestamp"].min()).date()
                    final_end = pd.to_datetime(final_df["Timestamp"].max()).date()

                    merged_file = f"{folder_path}/{customer_name}_{device_name}_{final_start}_{final_end}.parquet"
                    final_df.to_parquet(merged_file, engine="pyarrow")
                    print(f"\t✅ Merged parquet saved: {merged_file}")

                    # Upload to GCS
                    gcs_path = f"{gcs_folder}/{customer_name}_{device_name}_{final_start}_{final_end}.parquet"
                    upload_to_gcs(merged_file, bucket_name, gcs_path)

                    # Delete local merged file
                    os.remove(merged_file)
                    print(f"\t🗑️ Deleted local merged parquet: {merged_file}")

                    # Delete chunk files
                    for file in chunk_files:
                        os.remove(file)
                    print(f"\t🧹 Deleted {len(chunk_files)} chunk files")

                except Exception as e:
                    print(f"\t❌ Failed to merge parquet files for {device_name}: {e}")

    except Exception as e:
        print(f"\t❌ Error processing customer {customer_name}: {e}")

# End timing
print(f"\n✅ Total time taken: {time.time() - start_time:.2f} seconds")
