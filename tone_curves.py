"""Project-wide tone curves. Each channel is sampled with a monotone cubic Hermite spline."""
from pathlib import Path
import numpy as np

CHANNELS = ('L', 'R', 'G', 'B')
IDENTITY = [[0, 0], [1, 1]]

def validate_curves(curves):
    if not isinstance(curves, dict) or set(curves) - set(CHANNELS):
        raise ValueError('曲線通道無效')
    for points in curves.values():
        if not isinstance(points, list) or not 2 <= len(points) <= 16:
            raise ValueError('每條曲線需要 2 至 16 個點')
        previous = -1
        for pt in points:
            if (not isinstance(pt, list) or len(pt) != 2 or
                any(type(v) not in (int, float) or not 0 <= v <= 1 for v in pt) or pt[0] <= previous):
                raise ValueError('曲線控制點無效')
            previous = pt[0]
        if points[0][0] != 0 or points[-1][0] != 1:
            raise ValueError('曲線必須包含兩端')

def evaluate(points, values):
    x, y = np.array(points).T
    widths = np.diff(x)
    slopes = np.diff(y) / widths
    tangent = np.zeros(len(x))
    tangent[0], tangent[-1] = slopes[0], slopes[-1]
    for j in range(1, len(x)-1):
        a, b = slopes[j-1:j+1]
        if a*b > 0:
            tangent[j] = 2*a*b/(a+b)
    j = np.searchsorted(x, values, side='right').clip(1, len(x)-1)-1
    t = (values-x[j])/widths[j]
    return ((1-t)**2*((1+2*t)*y[j]+t*widths[j]*tangent[j]) +
            t*t*((3-2*t)*y[j+1]+(t-1)*widths[j]*tangent[j+1])).clip(0, 1)

def append_filter(curves, graph, current, folder):
    if not any(any(x != y for x,y in points) for points in curves.values()):
        return current
    base = evaluate(curves.get('L', IDENTITY), np.linspace(0, 1, 256))
    values = np.column_stack([evaluate(curves.get(c, IDENTITY), base) for c in 'RGB'])
    # Match the 8-bit linear-interpolated preview table at each knot.
    values = np.floor(values*255+.5)/255
    with (Path(folder)/'master-curves.cube').open('w', encoding='ascii') as f:
        f.write('LUT_1D_SIZE 256\n')
        np.savetxt(f, values, fmt='%.9f')
    graph.append(f'[{current}]lut1d=file=master-curves.cube:interp=linear[mastercurves]')
    return 'mastercurves'
