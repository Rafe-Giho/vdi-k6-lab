"""Item 7 internal measurements. WebSocket payload and container traffic stay separate."""
import csv
import json
from math import fsum
from pathlib import Path


SECONDS = 600
PHASES = {'work': (0, 300), 'video': (300, SECONDS), 'total': (0, SECONDS)}
FLAGS = ('workConfirmed', 'videoConfirmed', 'continuous')
STAGES = ('bandwidth-start', 'bandwidth-sample', 'bandwidth-end')
ETH_FIELDS = ('ethUpBytes', 'ethDownBytes')
DIRECTIONS = ('up', 'down', 'combined')


def _integer(event, field):
    value = event.get(field)
    # The source is JS. Reject booleans, negative deltas and lossy counters.
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ValueError(f'7번 {field} 정수 범위 확인 필요')
    return value


def _mbps(byte_count, seconds=1):
    return byte_count * 8 / (1_000_000 * seconds)


def _stats(samples, start, stop):
    result = {}
    for direction, values in zip(DIRECTIONS, zip(*samples[start:stop])):
        peak = max(values)
        result[direction] = dict(meanMbps=_mbps(sum(values), len(values)),
                                 peakMbps=_mbps(peak), peakSecond=start + values.index(peak))
    return result


def _summaries(samples):
    return {name: _stats(samples, *bounds) for name, bounds in PHASES.items()}


def _average(rounds):
    # An average of three independent maxima has no single peak timestamp.
    def mean(phase, direction, field):
        return fsum(r[phase][direction][field] for r in rounds) / len(rounds)

    return {phase: {d: dict(meanMbps=mean(phase, d, 'meanMbps'),
                           peakMbps=mean(phase, d, 'peakMbps'), peakSecond=None)
                    for d in DIRECTIONS} for phase in PHASES}


def _triple(event, up='upBytes', down='downBytes'):
    sent, received = _integer(event, up), _integer(event, down)
    # Add simultaneous bytes first. The two directions can peak at different times.
    return sent, received, sent + received


def _columns(triple):
    return (*triple, *(_mbps(n) for n in triple))


def summarize_bandwidth(round_events, out):
    """Validate 3 continuous 300 s + 300 s rounds, then save a CSV and internal summary.

    Invalid structure raises ValueError before writing. Unverified activity is
    reported with valid=False, preserving the observations without awarding points.
    """
    if not isinstance(round_events, list) or len(round_events) != 3:
        raise ValueError('7번은 3회 측정이 필요합니다.')
    rounds, rows, issues = [], [], []
    eth = None
    owner = None
    for number, events in enumerate(round_events, 1):
        if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
            raise ValueError(f'7번 {number}회차 이벤트 형식 오류')
        marks = [e for e in events if e.get('stage') in STAGES]
        if (len(marks) != SECONDS + 2 or marks[0]['stage'] != STAGES[0]
                or marks[-1]['stage'] != STAGES[2]):
            raise ValueError(f'7번 {number}회차 시작·종료 및 600개 표본 확인 필요')
        for e in marks:
            if 'user' in e:
                if not isinstance(e['user'], str) or not e['user'] or owner not in (None, e['user']):
                    raise ValueError('7번 측정 중 세션 사용자 변경')
                owner = e['user']

        start = _integer(marks[0], 'startMs')
        end = _integer(marks[-1], 'endMs')
        if end - start < SECONDS * 1000 or (rounds and start < rounds[-1]['endMs']):
            raise ValueError(f'7번 {number}회차 측정 구간 부족 또는 회차 중첩')
        flags = {key: marks[-1].get(key) for key in FLAGS}
        if any(type(flag) is not bool for flag in flags.values()):
            raise ValueError(f'7번 {number}회차 업무·영상·연결 확인값 오류')
        for key, label in zip(FLAGS, ('일반 업무', '영상 시청', '연속 연결')):
            if not flags[key]:
                issues.append(f'{number}회차 {label} 미확인')

        samples, network = [], []
        for second, event in enumerate(marks[1:-1]):
            if event['stage'] != STAGES[1] or _integer(event, 'second') != second:
                raise ValueError(f'7번 {number}회차 {second}초 표본 누락·중복 또는 순서 오류')
            if eth is None:
                eth = ETH_FIELDS[0] in event
            if any((k in event) != eth for k in ETH_FIELDS):
                raise ValueError('7번 eth0 상·하행 표본은 세 회차 모두 있어야 합니다.')
            samples.append(_triple(event))
            if eth:
                network.append(_triple(event, *ETH_FIELDS))
            phase = 'work' if second < PHASES['video'][0] else 'video'
            rows.append((number, second, start + 1000 * second, phase,
                         *_columns(samples[-1]), *(_columns(network[-1]) if eth else ())))

        current = dict(round=number, startMs=start, endMs=end, **flags, **_summaries(samples))
        for phase, label in (('work', '일반 업무'), ('video', '영상')):
            if not current[phase]['combined']['peakMbps']:
                issues.append(f'{number}회차 {label} 구간 WebSocket 전송량 없음')
        if eth:
            current['eth0'] = _summaries(network)
        rounds.append(current)

    average = _average(rounds)
    fields = ['upBytes', 'downBytes', 'combinedBytes', 'upMbps', 'downMbps', 'combinedMbps']
    if eth:
        average['eth0'] = _average([r['eth0'] for r in rounds])
        fields += ['eth' + k[0].upper() + k[1:] for k in fields]
    result = dict(source='websocket-payload', points=None, valid=not issues,
                  rounds=rounds, average=average, issues=issues)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    csv_path, json_path = out / 'bandwidth.csv', out / 'bandwidth.json'
    if csv_path.exists() or json_path.exists():
        raise FileExistsError('7번 분석 결과가 이미 있습니다.')
    with csv_path.open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['round', 'second', 'startMs', 'phase', *fields])
        writer.writerows(rows)
    with json_path.open('x', encoding='utf8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return result
