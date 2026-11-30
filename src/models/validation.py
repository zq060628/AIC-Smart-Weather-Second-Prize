from src.data.preprocess import validate_weather


def chronological_split(frame):
    """70/15/15 by unique valid times, plus issuance-time embargo if available."""
    frame = validate_weather(frame)
    times = sorted(frame.time.unique())
    if len(times) < 20:
        raise ValueError("至少需要 20 个时间点进行 Train/Validation/Test 时间切分")
    val_start, test_start = times[int(len(times) * .7)], times[int(len(times) * .85)]
    training = frame[frame.time < val_start]
    validation = frame[(frame.time >= val_start) & (frame.time < test_start)]
    test = frame[frame.time >= test_start]
    if "issued_at" in frame:
        training = training[training.time < validation.issued_at.min()]
        validation = validation[validation.time < test.issued_at.min()]
    if len(training) < 12 or len(validation) < 2 or len(test) < 2:
        raise ValueError("时间切分/起报时间隔离后样本不足：训练至少12，验证与测试至少2")
    assert training.time.max() < validation.time.min() < test.time.min()
    return training, validation, test
