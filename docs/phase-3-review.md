# Phase 3 review

## Recap

The three requested model families completed 18 Optuna trials across four expanding windows. PyTorch led validation. XGBoost led the local models on the 91-day final test. NDF beat every model. A repeated-hour failure prevents deployment of the validation candidate. All failures remain in the published metrics.

[Model card](model_card.md) · [Measured results](phase-3-results.md) · [Training and replay](training.md)

## Five interview questions

### 1. How did you prevent leakage while tuning?

For each origin I restricted labels to complete days ending two days before the target, then checked publication times. Historical features retain their own original cutoffs. I fit scaling inside the training prefix and compared each trial on identical future dates. Only training minibatches shuffled. I froze parameters, preprocessing and model weights before acquiring test data.

### 2. Why did you leave weather out?

The archive specifies a forecast horizon. I could not prove publication by each historical cutoff. I retained the weather client and availability tests and used one demand-and-calendar projection for all three models. I would collect timestamped pre-cutoff forecasts before measuring incremental weather value.

### 3. Why didn't you switch to XGBoost when it beat PyTorch?

PyTorch was selected on validation. A switch after inspecting the final quarter would reuse the test for selection. I reported XGBoost's lower test MAE, kept the original selection record and blocked deployment. A later promotion decision needs independent data.

### 4. How did you diagnose the PyTorch failure?

I examined the largest absolute errors by UTC interval. The two worst occurred in the repeated autumn hour. I checked the trained scaler and found it transformed a rare flag from one to nearly 120. A controlled input perturbation changed the network output dramatically. The next development experiment should leave binary features unscaled and include explicit transition stress tests.

### 5. How did you verify SHAP?

I used XGBoost's native TreeSHAP contributions. For each row, I summed signed feature contributions and the base term, then compared that sum with the original forecast in MW. The maximum discrepancy was 0.0422 MW. I ranked features by average absolute contribution, preserving the distinction between model attribution and causal impact.

## CV bullet

Built and evaluated Ridge, XGBoost and PyTorch demand forecasts using 18 Optuna trials and rolling validation. Reduced MAE by 17.9% against weekly persistence with XGBoost across 4,370 held-out GB settlement periods, and diagnosed a daylight-saving failure in the neural network.

## Suggested commit

`feat: train and evaluate three day-ahead demand models with frozen holdout and TreeSHAP`
