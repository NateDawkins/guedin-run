"""Bounded Garmin reads for MCP, with explicit units and no route coordinates."""

from garminconnect import GarminConnectNotFoundError
from garminconnect.activity_details import parse_activity_detail_metrics

from activity_analysis_data import LAP_FIELDS
from athlete_context import number
from garmin_import import fetch_resources

MAX_CHART_SAMPLES = 100_000
SUMMARY_FIELDS = {**LAP_FIELDS, 'calories': 'calories_kcal',
                  'averageRunningCadenceInStepsPerMinute': 'average_cadence_spm',
                  'averageBikingCadenceInRevPerMinute': 'average_cycling_cadence_rpm',
                  'minElevation': 'minimum_altitude_m', 'maxElevation': 'maximum_altitude_m'}
INTERVAL_NUMBERS = {*LAP_FIELDS, 'splitIndex', 'stepIndex', 'stepOrder', 'startTimeOffset',
                    'endTimeOffset', 'startDistance', 'endDistance', 'totalDistance',
                    'totalDuration', 'averageRunCadence', 'averageBikeCadence', 'workoutStepIndex',
                    'endConditionValue', 'targetValueOne', 'targetValueTwo', 'zoneNumber'}
INTERVAL_TEXT = {'startTimeGMT', 'startTimeLocal', 'intensityType', 'splitType', 'stepTypeKey',
                 'stepType', 'lapType', 'executionStatus', 'conditionTypeKey', 'workoutTargetTypeKey'}
INTERVAL_CONTAINERS = {'lapDTOs', 'splits', 'splitDTOs', 'activitySplits', 'typedSplits',
                       'activityTypedSplits', 'steps', 'stepDTOs', 'stepDetails', 'workoutSteps',
                       'workoutStepDetails', 'workoutStepDTOs', 'activityStepDetails', 'stepSummaries',
                       'stepDTO', 'workoutStep', 'stepType', 'lapDTO', 'summaryDTO',
                       'endCondition', 'targetType'}
SERIES_CHANNELS = {
    'timer_s': 'sumDuration', 'elapsed_s': 'sumElapsedDuration',
    'heart_rate_bpm': 'directHeartRate', 'pace_s_per_km': 'directSpeed',
    'running_cadence_spm': 'directRunCadence', 'cycling_cadence_rpm': 'directBikeCadence',
    'power_w': 'directPower', 'altitude_m': 'directElevation',
}


def short_text(value, limit=120):
    return value[:limit] if isinstance(value, str) else None


def activity_summary(raw, activity_id):
    if not isinstance(raw, dict) or str(raw.get('activityId')) != str(activity_id):
        raise ValueError('Invalid activity summary')
    metrics = raw.get('summaryDTO', raw)
    sport = raw.get('activityTypeDTO') or raw.get('activityType') or {}
    result = {dest: number(metrics[key]) for key, dest in SUMMARY_FIELDS.items() if key in metrics}
    speed = result.get('average_speed_mps')
    return {'activity_id': activity_id, 'name': short_text(raw.get('activityName')),
            'sport': short_text(sport.get('typeKey'), 60),
            'start_time_local': short_text(metrics.get('startTimeLocal'), 30),
            'average_pace_s_per_km': round(1000 / speed, 2) if speed and speed > 0 else None,
            **result}


def optional_resource(read):
    try:
        return read()
    except GarminConnectNotFoundError:
        return None


def interval_data(value, budget, depth=0):
    if depth > 8:
        budget[0] = 0
        return None
    if not budget[0]:
        return None
    budget[0] -= 1
    if isinstance(value, list):
        result = []
        for item in value:
            if not budget[0]:
                break
            result.append(interval_data(item, budget, depth + 1))
        return result
    if not isinstance(value, dict):
        return None
    return {
        **{key: number(value[key]) for key in INTERVAL_NUMBERS & value.keys()},
        **{key: short_text(value[key], 60) for key in INTERVAL_TEXT & value.keys()},
        **{key: interval_data(value[key], budget, depth + 1)
           for key in INTERVAL_CONTAINERS & value.keys() if isinstance(value[key], (dict, list))},
    }


def activity_intervals(client, activity_id, kind, offset, limit):
    reads = fetch_resources(client, activity_id)
    reads['typed_splits'] = lambda: client.get_activity_typed_splits(str(activity_id))
    kinds = (kind,) if kind else ('laps', 'splits', 'typed_splits', 'workout_steps')
    result = {}
    stop = offset + limit
    for key in kinds:
        raw = optional_resource(reads[key])
        if raw is None:
            result[key] = {'status': 'unavailable', 'data': None, 'next_offset': None, 'truncated': False}
            continue
        if isinstance(raw, list):
            total, page = len(raw), raw[offset:stop]
        elif isinstance(raw, dict):
            collections = {name: raw[name] for name in INTERVAL_CONTAINERS & raw.keys()
                           if isinstance(raw[name], list)}
            total = max(map(len, collections.values()), default=0)
            page = {**raw, **{name: rows[offset:stop] for name, rows in collections.items()}}
        else:
            raise ValueError('Invalid interval resource')
        budget = [500]
        data = interval_data(page, budget)
        status = 'unmapped' if raw and not data and not total else 'ok'
        result[key] = {'status': status, 'data': data, 'truncated': budget[0] == 0,
                       'next_offset': stop if stop < total else None}
    return {'activity_id': activity_id, **result}


def activity_series(client, activity_id, offset, limit):
    raw = optional_resource(lambda: client.get_activity_details(
        str(activity_id), maxchart=MAX_CHART_SAMPLES, maxpoly=0))
    if raw is None:
        return {'activity_id': activity_id, 'status': 'unavailable', 'samples': [], 'next_offset': None}
    records = parse_activity_detail_metrics(raw)
    channels = [label for label, key in SERIES_CHANNELS.items() if any(key in row for row in records)]
    rows = []
    for index, record in enumerate(records[offset:offset + limit], start=offset):
        sample = {label: number(record.get(SERIES_CHANNELS[label])) for label in channels}
        if 'pace_s_per_km' in sample:
            speed = sample['pace_s_per_km']
            sample['pace_s_per_km'] = round(1000 / speed, 2) if speed and speed > 0 else None
        rows.append({'index': index, **sample})
    reported = raw.get('totalMetricsCount')
    return {'activity_id': activity_id, 'status': 'ok', 'channels': channels, 'samples': rows,
            'offset': offset, 'sample_count': len(records), 'garmin_total_metrics_count': number(reported),
            'upstream_may_be_downsampled': len(records) >= MAX_CHART_SAMPLES or (
                type(reported) is int and reported > len(records)),
            'next_offset': offset + limit if offset + limit < len(records) else None}
