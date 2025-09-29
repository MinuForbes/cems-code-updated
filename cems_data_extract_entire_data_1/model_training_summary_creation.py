import os
import warnings as wr
import pandas as pd
import numpy as np
from prophet import Prophet
from bayes_opt import BayesianOptimization
from joblib import dump
from sklearn.metrics import mean_absolute_percentage_error
import live_data

wr.filterwarnings("ignore")

# Modified get_filtered_dataframe to use 'Company Name' instead of 'Industry'
def get_filtered_dataframe(final_df, selected_company, selected_unit):
    filtered_df = final_df[(final_df['Company Name'] == selected_company) & 
                          (final_df['Device Name'] == selected_unit)]
    if filtered_df.empty:
        print(f"No data available for Company: {selected_company}, Unit: {selected_unit}")
    return filtered_df

def timestamp_conversion_cleaning_cols(temp):
    temp['Timestamp'] = pd.to_datetime(temp['Timestamp'], errors='coerce')
    temp = temp.dropna(subset=['Timestamp'])
    exclude_column = 'Timestamp'
    temp.loc[:, temp.columns != exclude_column] = temp.loc[:, temp.columns != exclude_column].apply(
        pd.to_numeric, errors='coerce'
    )
    columns_to_remove = ["index", "ts"]
    temp = temp.drop(columns=[col for col in columns_to_remove if col in temp.columns])
    temp.set_index('Timestamp', inplace=True)
    temp = temp.resample('1H').mean()
    temp = temp.reset_index()
    column_mapping = {
        'S002G1F79': 'Pressure',
        'S002G1F7D': 'Purge Status',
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
        'Timestamp': 'Timestamp'
    }
    temp.rename(columns=column_mapping, inplace=True)
    columns_to_remove = ["Purge Status", "Opacity Normalized", "Pressure x Opacity", "ts", "index","Company Name","Device Name","Device_ID","Customer"]
    temp = temp.drop(columns=[col for col in columns_to_remove if col in temp.columns])
    temp.set_index('Timestamp', inplace=True)
    return temp

def outlier_removal(temp):
    columns_to_interpolate = ['Pressure','Choking (%)','Detector1', 'Detector2', 'Detector3',
                             'Detector4', 'Detector5', 'Opacity (%)',
                             'Dust_Detector1', 'Dust_Detector2']
    existing_columns = [col for col in columns_to_interpolate if col in temp.columns]
    if existing_columns:
        Q1 = temp[existing_columns].quantile(0.25)
        Q3 = temp[existing_columns].quantile(0.75)
        IQR = Q3 - Q1
        lower_bound = Q1 - 1.5 * IQR
        upper_bound = Q3 + 1.5 * IQR
        temp = temp[~((temp[existing_columns] < lower_bound) | (temp[existing_columns] > upper_bound)).any(axis=1)]
        temp.reset_index(inplace=True)
    return temp

def interpolation(temp1):
    if 'Timestamp' not in temp1.columns:
        return temp1
    
    temp1.set_index('Timestamp', inplace=True)
    columns_to_interpolate = ['Pressure', 'Choking (%)', 'Detector1', 'Detector2', 'Detector3',
                             'Detector4', 'Detector5', 'Opacity (%)',
                             'Dust_Detector1', 'Dust_Detector2']
    existing_columns = [col for col in columns_to_interpolate if col in temp1.columns]
    
    if not existing_columns:
        temp1.reset_index(inplace=True)
        return temp1

    temp1[existing_columns] = temp1[existing_columns].apply(pd.to_numeric, errors='coerce')
    temp1[existing_columns] = temp1[existing_columns].interpolate(method='time')
    temp1[existing_columns] = temp1[existing_columns].interpolate(method='linear', limit_direction='forward')
    temp1[existing_columns] = temp1[existing_columns].interpolate(method='linear', limit_direction='backward')
    temp1.reset_index(inplace=True)
    return temp1


# Rest of your utility functions remain the same (timestamp_conversion_cleaning_cols, outlier_removal, interpolation)

def train_prophet_model(data, parameter):
    """Bayesian optimization and model training for a single parameter"""
    def prophet_mape(changepoint_prior_scale, changepoint_range, n_changepoints, fourier_order):
        model = Prophet(
            changepoint_prior_scale=changepoint_prior_scale,
            changepoint_range=changepoint_range,
            n_changepoints=int(n_changepoints),
            seasonality_mode="multiplicative"
        )
        model.add_seasonality(name="hourly", period=24, fourier_order=int(fourier_order))
        
        # Train-test split
        train_size = int(len(data) * 0.8)
        train, test = data.iloc[:train_size], data.iloc[train_size:]
        model.fit(train)
        
        future = model.make_future_dataframe(periods=len(test), freq="1H")
        forecast = model.predict(future)
        
        y_true = test['y'].values
        y_pred = forecast['yhat'][-len(test):].values
        return -mean_absolute_percentage_error(y_true, y_pred)

    pbounds = {
        "changepoint_prior_scale": (0.001, 0.5),
        "changepoint_range": (0.8, 0.95),
        "n_changepoints": (10, 100),
        "fourier_order": (5, 20)
    }
    
    optimizer = BayesianOptimization(f=prophet_mape, pbounds=pbounds, random_state=42)
    optimizer.maximize(init_points=5, n_iter=15)
    
    best_params = optimizer.max["params"]
    model = Prophet(
        changepoint_prior_scale=best_params["changepoint_prior_scale"],
        changepoint_range=best_params["changepoint_range"],
        n_changepoints=int(best_params["n_changepoints"]),
        seasonality_mode="multiplicative"
    )
    model.add_seasonality(name="hourly", period=24, fourier_order=int(best_params["fourier_order"]))
    model.fit(data)
    return model

def process_all_combinations(final_df, output_dir="models"):
    """Process all company-unit-parameter combinations"""
    os.makedirs(output_dir, exist_ok=True)
    
    companies = final_df["Company Name"].unique()
    results = []
    
    for company in companies:
        company_df = final_df[final_df["Company Name"] == company]
        units = company_df["Device Name"].unique()
        
        for unit in units:
            print(f"\nProcessing Company: {company}, Unit: {unit}")
            
            # Data preprocessing
            df = get_filtered_dataframe(final_df, company, unit)
            df = timestamp_conversion_cleaning_cols(df)
            df = outlier_removal(df)
            df = interpolation(df)
            
            if df.empty:
                print(f"Skipping - No data after preprocessing")
                continue
                
            # Get all available parameters
            parameters = [col for col in df.columns if col not in ["Timestamp"] and pd.api.types.is_numeric_dtype(df[col])]
            
            for param in parameters:
                print(f"  Training model for parameter: {param}")
                
                # Prepare Prophet data
                data = df[["Timestamp", param]].copy()
                data.columns = ["ds", "y"]
                data = data.dropna()
                
                if len(data) < 10:
                    print(f"    Skipping - Only {len(data)} valid data points")
                    continue
                
                try:
                    # Train and save model
                    model = train_prophet_model(data, param)
                    filename = f"{output_dir}/prophet_{company}{unit}{param}.joblib".replace("/", "_")
                    dump(model, filename)
                    results.append({
                        'company': company,
                        'unit': unit,
                        'parameter': param,
                        'model_file': filename,
                        'data_points': len(data),
                        'status': 'success'
                    })
                    print(f"    Saved model to {filename}")
                except Exception as e:
                    results.append({
                        'company': company,
                        'unit': unit,
                        'parameter': param,
                        'error': str(e),
                        'status': 'failed'
                    })
                    print(f"    Failed: {str(e)}")
    
    # Save processing summary
    summary_df = pd.DataFrame(results)
    summary_df.to_csv(f"{output_dir}/model_training_summary.csv", index=False)
    return summary_df

if __name__ == '__main__':
    final_df = live_data.final_df
    
    print("Starting model training for all companies...")
    summary = process_all_combinations(final_df)
    
    print("\nTraining complete! Summary:")
    print(summary[['company', 'unit', 'parameter', 'status']])
    
    print(f"\nModels saved to: {os.path.abspath('models')}")
    print(f"Summary saved to: {os.path.abspath('models/model_training_summary.csv')}")