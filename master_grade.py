"""Project-wide grade applied after picture compositing and before captions."""
import colorsys
import tone_curves
from pathlib import Path
import numpy as np
from lut_support import validate_cube_file, write_cube

DEFAULT = dict(brightness=0., contrast=1., saturation=1., hue=0., chroma=0., value=1.,
               lut_path='', lut_intensity=1., curves={})
LIMITS = dict(brightness=(-1,1),contrast=(0,3),saturation=(0,3),hue=(0,360),
              chroma=(0,1),value=(0,1),lut_intensity=(0,1))

def validate(grade):
    if not isinstance(grade,dict) or grade.keys()-DEFAULT.keys():
        raise ValueError('無效的全片調色欄位')
    g=DEFAULT | grade
    for k,(lo,hi) in LIMITS.items():
        if type(g[k]) not in (float,int) or not lo<=g[k]<=hi:
            raise ValueError('全片調色超出範圍：'+k)
    tone_curves.validate_curves(g['curves'])
    path=g['lut_path']
    if not isinstance(path,str) or path.startswith(('\\\\','//')):
        raise ValueError('請選本機 LUT')
    if path: validate_cube_file(path)
    return g

def filter_nodes(grade, graph, current, folder, stage_lut, staged):
    g=validate(grade)
    path=g['lut_path']
    strength=g['lut_intensity']
    if path and strength:
        lut=stage_lut(path,Path(folder),staged)
        if strength==1:
            graph.append(f'[{current}]{lut}[masterlut]')
        else:
            graph.extend([f'[{current}]format=gbrp,split=2[baseRGB][lutInput]',
                          f'[lutInput]{lut},format=gbrp[lookRGB]',
                          f"[baseRGB][lookRGB]blend=all_expr='A*{1-strength:.9g}+B*{strength:.9g}'[masterlut]"])
        current='masterlut'
    gains=colorsys.hsv_to_rgb(g['hue']/360,g['chroma'],g['value'])
    if (g['brightness'],g['contrast'],g['saturation'],gains)==(0,1,1,(1,1,1)):
        return tone_curves.append_filter(g["curves"], graph, current, folder)
    # Affine RGB controls, clamped once at the output to match the preview shader.
    axis=np.linspace(0,1,17)
    b,green,r=np.meshgrid(axis,axis,axis,indexing='ij')
    rgb=np.stack((r,green,b),axis=-1)
    rgb=(rgb-.5)*g['contrast']+.5+g['brightness']
    y=(rgb @ [.2126,.7152,.0722])[...,None]
    data=(y+(rgb-y)*g['saturation'])*gains
    # Keep the unbounded lattice; the renderer clamps interpolated RGB at the pixel.
    write_cube(dict(size=17,data=data.ravel()),Path(folder)/'master-controls.cube')
    graph.append(f'[{current}]lut3d=file=master-controls.cube:interp=trilinear[mastergrade]')
    return tone_curves.append_filter(g['curves'], graph, 'mastergrade', folder)
