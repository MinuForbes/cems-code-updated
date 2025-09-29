1. cems_data_extract_entire_data_1 : 

-- Implemented as : Cloud_Run (Jobs) in GCP Cloud

-- Name : extract-store-all-data-job

-- This file will run only once,  this is used to extract the entire data and store in folder

-- In cems-models ->  train_data_test1 --> 

-- All industries are saved as Industry_Name_UnitI_start_end_End_data.parquet
   Eg :ADANI INFRASTRUCTURE MANAGEMENT SERVICES LTD-UDUPI THERMAL POWER PLANT_Adani- Udupi Unit 1_2024-10-01_2025-09-04.parquet


2. cems_generate_report_2

-- Implemented as : Cloud_Run (Jobs) in GCP Cloud 

-- Name : generate-report-job

-- This will run on daily basis and consolidated report is generated and stored in a location 


3. cems_live_data_2

-- Implemented as : Cloud_Run (Jobs) in GCP Cloud

--Name : live-data-job

-- Runs on 5th and 20th of every month

-- combines with the existing dataset and merged dataset in parquet format is created.

4. cems_train_models_5 :

-- Implemented as : Cloud_Run (Jobs) in GCP Cloud

-- Name : train-models-job

-- Runs on 5th and 20th of every month

-- Runs prophet model and create Trained joblib files, stored in cems-models --> models_test1

5. cems_forecasting_test_1 :

-- Implemented as : Cloud_Run (Services) in GCP Cloud 

-- Name : cems-forecast-application-v3-service

-- This will run only when deployed, it is hosted on port and live 

-- "cems-models" --> "models_test1/model_training_summary.csv" (contains all models names, parameters and Industry name as dictionary in csv format)

