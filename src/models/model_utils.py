import numpy as np
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


def regression_metrics(reference, prediction):
    reference, prediction = np.asarray(reference), np.asarray(prediction)
    return dict(mae=float(mean_absolute_error(reference, prediction)),
                rmse=float(np.sqrt(mean_squared_error(reference, prediction))),
                r2=float(r2_score(reference, prediction)), bias=float(np.mean(prediction - reference)))
