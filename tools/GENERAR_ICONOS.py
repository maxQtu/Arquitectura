"""Original vector artwork for Arquitectura. Built from basic CAD primitives.
No external artwork, fonts, SVG path data or icon packs are used.
All geometry is authored here from the command names and their meanings.
SPDX-License-Identifier: GPL-3.0-or-later
"""
from pathlib import Path
from html import escape
import math, json, hashlib
import argparse
parser=argparse.ArgumentParser(description='Regenerar los iconos propios de Arquitectura.')
parser.add_argument('plugin_dir',type=Path,help='Carpeta arquitectura/ de una copia de trabajo')
args=parser.parse_args()
ROOT=args.plugin_dir.resolve()
BASE=ROOT
assert (ROOT/'__init__.py').is_file(), 'Carpeta de plugin incorrecta'
D='#D4D4D4'; A='#86BADD'; R='#CB4C4C'; G='#A4C7BC'; O='#B97A2B'; M='#B9B9B9'
ART={}; LABEL={}; CATEGORY={}
cat=''
def path(d,c=D,w=1.5,fill='none',dash=None):
 return f'<path d="{d}" stroke="{c}" stroke-width="{w}" fill="{fill}"'+(f' stroke-dasharray="{dash}"' if dash else '')+'/>'
def line(x,y,X,Y,c=D,w=1.5,dash=None):return path(f'M{x:g} {y:g}L{X:g} {Y:g}',c,w,dash=dash)
def rect(x,y,w,h,c=D,sw=1.5,fill='none'):return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" stroke="{c}" stroke-width="{sw}" fill="{fill}"/>'
def circle(x,y,r,c=D,w=1.5,fill='none',dash=None):return f'<circle cx="{x}" cy="{y}" r="{r}" stroke="{c}" stroke-width="{w}" fill="{fill}"'+(f' stroke-dasharray="{dash}"' if dash else '')+'/>'
def pts(*pairs,c=A,r=1.05):return ''.join(circle(x,y,r,c,0,c) for x,y in pairs)
def cross(x,y,r=2,c=R,w=1.6):return line(x-r,y-r,x+r,y+r,c,w)+line(x+r,y-r,x-r,y+r,c,w)
def plus(x,y,r=2,c=A,w=1.5):return line(x-r,y,x+r,y,c,w)+line(x,y-r,x,y+r,c,w)
def arrow(x,y,X,Y,c=A,w=1.5,head=3,solid=False):
 a=math.atan2(Y-y,X-x); a1=(X-head*math.cos(a-.52),Y-head*math.sin(a-.52));a2=(X-head*math.cos(a+.52),Y-head*math.sin(a+.52))
 return line(x,y,X,Y,c,w)+path(f'M{a1[0]:.2f} {a1[1]:.2f}L{X:g} {Y:g}L{a2[0]:.2f} {a2[1]:.2f}'+('Z' if solid else ''),c,w,c if solid else 'none')
def double_arrow(x,y,X,Y,c=A):return arrow(x,y,X,Y,c,1.35,2.7)+arrow(X,Y,x,y,c,1.35,2.7)
def group(s,tx=0,ty=0,scale=1):return f'<g transform="translate({tx} {ty}) scale({scale})">{s}</g>'
def add(name,label,art):
 assert name not in ART,name
 ART[name]=art;LABEL[name]=label;CATEGORY[name]=cat

def paper(c=D):return path('M5 2.8H15L20 7.8V21H5ZM15 2.8V8H20',c)
def grid(x=3,y=4,w=18,h=16,cols=3,rows=3,c=D):
 return rect(x,y,w,h,c)+''.join(line(x+w*i/cols,y,x+w*i/cols,y+h,c,1.2) for i in range(1,cols))+''.join(line(x,y+h*i/rows,x+w,y+h*i/rows,c,1.2) for i in range(1,rows))
def book():return path('M2.5 4Q8 2.5 12 6Q16 2.5 21.5 4V19Q16 17.5 12 21Q8 17.5 2.5 19ZM12 6V21',D)+line(5,8,9,9,A)+line(15,9,19,8,A)
def catalog(symbol):return group(symbol,0,2,.80)+path('M18.5 6H21.5M18.5 11H21.5M18.5 16H21.5',A,1.4)
def mini_badge(symbol):return group(symbol,13,13,.44)
def pencil():return path('M4 16L15.5 4.5L19.5 8.5L8 20L3 21ZM13.5 6.5L17.5 10.5',A)
def edit(symbol):return group(symbol,0,0,.78)+group(pencil(),12,12,.46)
def delete(symbol):return group(symbol,0,0,.78)+cross(18,18,3.8)
def refresh(c=A):return path('M19 8A8 8 0 0 0 5 7M5 7V2.8M5 7H9.2M5 16A8 8 0 0 0 19 17M19 17V21.2M19 17H14.8',c)
def eye(c=D):return path('M2.5 12Q12 1.5 21.5 12Q12 22.5 2.5 12Z',c)+circle(12,12,3,A)
def stack():return path('M3 8L12 3L21 8L12 13ZM3 12.5L12 17.5L21 12.5M3 17L12 22L21 17',D)+path('M6 8L12 4.8L18 8',A,1.1)
def cube():return path('M12 2.5L21 7.5V17L12 22L3 17V7.5ZM3 7.5L12 12.5L21 7.5M12 12.5V22',D)+path('M7.5 5L16.5 10',A,1.2)
def folder():return path('M2.5 6H9L11 8H21V20H2.5ZM2.5 8H11',D)
def link():return path('M9 15L6.5 17.5A3.5 3.5 0 0 1 1.5 12.5L6 8A3.5 3.5 0 0 1 11 8M15 9L17.5 6.5A3.5 3.5 0 0 1 22.5 11.5L18 16A3.5 3.5 0 0 1 13 16',D)+line(8,16,16,8,A)
def house():return path('M2.5 10L12 3L21.5 10M5 8.5V21H19V8.5M10 21V14H14V21',D)
def building():return path('M3 21V7H10V3H21V21ZM3 13H10V21M13.5 7H17.5M13.5 11H17.5M13.5 15H17.5',D)+line(10,7,10,13,A)
def room():return path('M3.5 20V4H20V11M20 17V20H3.5M20 11L14 17',D)+path('M20 17A6 6 0 0 0 14 11',A,1.1)
def hatch():return rect(3.5,3.5,17,17)+path('M4 10L10 4M4 16L16 4M5 20L20 5M11 20L20 11M17 20L20 17',A,1.1)
def nodes(poly=False):return path('M3.5 17L8 5L19 7L20.5 18'+('Z' if poly else ''),D)+pts((3.5,17),(8,5),(19,7),(20.5,18))
def dim():return path('M4 5V20M20 5V20M4 11H20M2 13L6 9M18 13L22 9',D)+line(8,6,16,6,A)
def stairs(n=5):return rect(5,3,14,18)+''.join(line(5,3+i*18/n,19,3+i*18/n,D,1.15) for i in range(1,n))+arrow(12,19,12,5,A,1.5,3)
def textglyph():return path('M4 20L10 4L16 20M6.5 14H13.5M18 8V20M16.5 8H20',D,1.65)
def lightning():return path('M13 2.5L5.5 13H11L10 21.5L19 10.5H13.2Z',A,1.5)
def wall():return path('M3 7H21V17H3ZM3 12H21M9 7V12M15 12V17',D,1.4)
def wall_plan():return path('M3 4H19V9H8V20H3Z',D,1.7)+path('M5.5 6.5H16.5M5.5 6.5V17.5',A,1.1,dash='2 2')
def door(double=False,glazed=False):
 s=path('M2.8 19.5H6V17H2.8ZM18 17H21.2V19.5H18Z',D,1.25,D)
 if double:
  s+=path('M6 18V10M18 18V10M6 10A8 8 0 0 1 12 18M18 10A8 8 0 0 0 12 18',A,1.35)
  if glazed:s+=path('M8 11V16M16 11V16',D,1.05)
 else:
  s+=path('M6 18V6M6 6A12 12 0 0 1 18 18',A,1.5)
  if glazed:s+=path('M8 8V16M6 12H8',D,1.1)
 return s

def sliding(n=2,tall=False):
 y,h=(3,18) if tall else (6,12)
 s=rect(3,y,18,h,D)
 for i in range(n):
  x=4.5+i*15/n; yy=y+2+(i%2)*2
  s+=rect(x,yy,15/n,h-4-(i%2)*2,A,1.2)
 return s+arrow(8, y+h-1.6,16,y+h-1.6,D,1.15,2.2)
def window(n=2,tall=False,case=False):
 y,h=(3,18) if tall else (5.5,13)
 s=rect(3,y,18,h,D)
 for i in range(n):
  x=3+i*18/n
  if i:s+=line(x,y,x,y+h,D,1.4)
  if case:
   m=x+18/n/2; s+=path(f'M{x+1.4:g} {y+1.5:g}L{m:g} {y+h/2:g}L{x+1.4:g} {y+h-1.5:g}',A,1.2)
  else:s+=path(f'M{x+2:g} {y+h-3:g}L{x+18/n-2:g} {y+3:g}',A,1.05)
 return s

def roof():return path('M2.5 13L12 5L21.5 13M4.5 15L12 9L19.5 15M5 16V21M19 16V21',D)+path('M12 5V9',A)
def slab():return path('M3 6H21V10H3ZM3 14H21V18H3Z',D)+path('M5 14L9 10M10 14L14 10M15 14L19 10',A,1.2)
def foundation():return path('M9 3H15V12H20V18H4V12H9ZM2 21H22M6 18L4 21M12 18L10 21M18 18L16 21',D)+path('M4 14H20',A,1.2)
def level():return path('M3 12H21M7 12L3 6H11Z',D,1.5)+path('M13 5H20M16.5 2.5V7.5M13 17H20',A,1.35)
def section():return path('M3 3H21V5.5H3ZM3 12H21V14.5H3ZM3 21H21M4.5 5.5V21M19.5 5.5V21',D,1.4)+path('M7.5 21V18H10.5V15H13.5M7.5 12V9H10.5V6',A,1.4)
def elev():return path('M3 21V8L12 3L21 8V21ZM3 12H21M8 7V10M16 7V10M8 15H11V21M15 15H18V18H15Z',D)+line(2,21,22,21,A)

cat='Muros y elementos constructivos'
add('wall_continuous','Muro continuo',wall_plan())
add('wall_rectangle','Muros en rectángulo',path('M3 3H21V21H3ZM7 7H17V17H7Z',D,1.5)+pts((3,3),(21,21)))
add('wall_curved','Muro curvo',path('M3 18A15 15 0 0 1 18 3L18 7A11 11 0 0 0 7 18ZM3 18L7 18',D,1.6)+path('M5 17A13 13 0 0 1 17 5',A,1.1,dash='2 2'))
add('wall_join','Unir muros',path('M3 3H7V12H21V16H3ZM11 12V3H15V12',D)+pts((9,14),(13,14)))
add('wall_move','Desplazar muro',path('M5 3V21M9 3V21M16 3V21M20 3V21',D,1.45)+double_arrow(7,12,18,12))
add('wall_move_many','Desplazar varios muros',path('M2.5 4H6V20H2.5ZM9 4H12.5V20H9ZM17 4H21V20H17Z',D,1.2)+arrow(4,12,20,12,A))
add('wall_delete','Borrar muro',delete(wall()))
add('wall_properties','Propiedades del muro',group(wall(),0,0,.72)+path('M14 13H22M14 17H22M14 21H22',A,1.3)+pts((16,13),(20,17),(17,21),r=1.5))
add('wall_catalog','Catálogo de muros',catalog(wall()))
add('pillar_rect','Pilar rectangular',rect(6,4,12,16,D,1.7)+path('M6 9L11 4M6 15L17 4M7 20L18 9M13 20L18 15',A,1.15))
add('pillar_circle','Pilar circular',circle(12,12,8,D,1.7)+path('M5 10L10 5M5 16L16 5M9 19L19 9M15 19L19 15',A,1.15))
add('pillar_catalog','Catálogo de pilares',catalog(rect(7,4,10,16,D,1.6)))
add('pillar_refresh','Actualizar pilares',group(rect(6,4,12,16),0,0,.68)+group(refresh(),11,11,.5))
add('foundation_catalog','Catálogo de cimentaciones',foundation())
add('slab_catalog','Catálogo de forjados',slab())
add('roof_catalog','Catálogo de cubiertas',catalog(roof()))
add('roof_flat','Cubierta plana',path('M3 8V13H21V8M3 10H21M5 13V20M19 13V20',D)+arrow(6,6,18,6,A,1.25))
add('roof_slope','Cubierta inclinada',roof()+arrow(12,11,18,17,A,1.2,2.3))
add('stair_run','Escalera de un tramo',stairs())
add('stair_two','Escalera de dos tramos',rect(3,3,18,18,D)+path('M12 7V21M3 7H21M3 11H12M3 15H12M3 19H12M12 11H21M12 15H21M12 19H21',D,1.05)+path('M7 19V5H17V18',A,1.4)+arrow(17,14,17,19,A,1.4,2.6))
add('stair_catalog','Catálogo de escaleras',catalog(stairs(4)))
add('ramp','Rampa',path('M3 19V15L20 5V19ZM5 15L18 7',D)+arrow(6,12.5,17,6,A))
add('railing_catalog','Catálogo de barandillas',path('M3 6L21 4M3 17L21 15M4 6V21M9 5.5V19M15 5V18M20 4V17',D)+path('M3 11L21 9',A,1.2))

cat='Puertas y ventanas'
add('door_interior','Puerta interior abatible',door())
add('door_glazed','Puerta interior acristalada',door(glazed=True))
add('door_double','Puerta interior doble',door(True))
add('door_double_glazed','Puerta doble acristalada',door(True,True))
add('door_entrance','Puerta de entrada',door()+arrow(12,3,12,8,A,1.4,2.4))
add('door_fixed','Puerta de entrada con fijo',path('M3 4H21V20H3ZM15 4V20M17 6L19 8M17 12L19 14',D)+path('M5 18L5 7L13 5V20Z',A,1.4)+pts((11,13),r=.8))
add('door_garage','Puerta seccional de garaje',rect(3,4,18,16,D)+path('M3 8H21M3 12H21M3 16H21',D,1.1)+arrow(12,17,12,6,A,1.4,2.4))
add('door_slide1','Puerta corredera de una hoja',path('M3 20V5H21M4 19H20M5 17V7H13V17Z',D)+arrow(7,12,18,12,A))
add('door_slide2','Puerta corredera de dos hojas',sliding(2,True)+path('M10 11H5M5 11L7 9M5 11L7 13M14 11H19M19 11L17 9M19 11L17 13',A,1.2))
add('door_slide_ext','Puerta exterior corredera',path('M3 20V4H21V20M3 19H21M5 17V6H14V17M8 8V15M11 8V15',D)+arrow(8,12,20,12,A))
add('door_wardrobe','Puerta de armario corredera',rect(3,3,18,18)+path('M12 3V21M7 10V14M17 10V14',D)+double_arrow(5,17,19,17,A))
add('door_elevator','Puerta de ascensor',rect(3,6,18,15)+line(12,6,12,21)+path('M8 4L10 2L12 4M14 2L16 4L18 2',A,1.3)+path('M10 13L6 13L8 11M6 13L8 15M14 13H18L16 11M18 13L16 15',A,1.2))
add('door_group_interior','Grupo de puertas interiores',group(door(),0,-1,.88)+path('M15 19.5H21M18 16.8V22.3',A,1.3))
add('door_group_exterior','Grupo de puertas exteriores',group(door(),0,-1,.85)+path('M14 21H22M18 17V21M16 19L18 17L20 19',A,1.45))
add('door_catalog','Catálogo de puertas',catalog(door()))
add('door_edit','Editar puerta',edit(door()))
add('door_delete','Borrar puerta',delete(door()))
add('win_1','Ventana de una hoja',window(1))
add('win_2case','Ventana abatible de dos hojas',window(2,False,True))
add('win_2slide','Ventana corredera de dos hojas',sliding(2))
add('win_vano','Vano sin carpintería',path('M3 5H7V19H3ZM17 5H21V19H17Z',D,1.5)+path('M8.5 6H15.5M8.5 18H15.5',A,1.15,dash='2 2'))
add('win_floor1','Ventanal de una hoja',window(1,True))
add('win_floor2','Ventanal corredera de dos hojas',sliding(2,True))
add('win_floor3','Ventanal corredera de tres hojas',sliding(3,True))
add('win_floorcase','Ventanal abatible',window(2,True,True))
add('win_store','Escaparate',window(3,True)+path('M3 7H21',D,1.1))
add('window_group','Grupo de ventanas',group(window(2),0,-1,.84)+plus(19,19,3))
add('window_floor_group','Grupo de ventanales',group(window(2,True),0,0,.84)+plus(19,19,3))
add('window_catalog','Catálogo de ventanas',catalog(window(2)))
add('win_edit','Editar ventana',edit(window(2)))
add('win_delete','Borrar ventana',delete(window(2)))
add('carpentry_memory','Memoria de carpinterías',paper()+group(window(2),4,7,.55)+path('M8 18H17',A,1.2))

cat='Estancias, superficies y rellenos'
add('room_auto','Detectar estancia',room()+pts((11,12),r=1.9))
add('room_points','Estancia por puntos',path('M4 19L5 5L17 4L20 17Z',D)+pts((4,19),(5,5),(17,4),(20,17)))
add('room_poly','Estancia por polígono',nodes(True)+circle(12,12,2.4,A,1.4))
add('room_rectangle','Estancia rectangular',rect(4,5,16,14)+pts((4,5),(20,19))+path('M9 15L12 8L15 15M10 13H14',A,1.2))
add('room_refresh','Actualizar estancia',group(room(),0,0,.7)+group(refresh(),11,11,.5))
add('room_sum','Sumar estancias',group(room(),0,0,.68)+path('M21 13H15L19 17L15 21H21',A,1.7))
add('room_table','Cuadro de superficies',grid(3,4,18,16,3,4)+path('M3 8H21',A,2))
add('room_summary','Resumen de superficies',grid(3,4,18,16,2,3)+path('M3 15H21',A,2)+path('M12 17H18',A,1.3))
add('area_included','Área incluida',rect(3,3,18,18)+rect(8,7,8,9,A,1.5)+pts((12,11.5)))
add('polygon_fill','Polígono de relleno',path('M4 18L5 5L16 3L21 12L16 21Z',D,1.6,A))
add('rectangle_fill','Rectángulo de relleno',rect(3.5,5.5,17,13,D,1.5,A)+pts((3.5,5.5),(20.5,18.5),c=D))
add('polygon_fill_point','Relleno por punto',path('M3.5 18L5 5L17 4L21 17L15 21Z',D)+circle(11,12,3,A,1.35)+pts((11,12),r=1.15))
add('polygon_fill_selected','Rellenar polígono seleccionado',path('M4 18L5 5L16 3L21 12L16 21Z',D,1.3,dash='2 1.8')+path('M8 16L8.5 8L14.5 6.5L17.5 12L14 17.5Z',A,1.1,A)+''.join(rect(x-.9,y-.9,1.8,1.8,D,.6,D) for x,y in ((4,18),(5,5),(16,3),(21,12),(16,21))))
add('hatch_enclosed','Rayar área encerrada',hatch())
add('hatch_on','Mostrar sombreados',group(hatch(),0,0,.75)+path('M14.5 18L17.5 21L22 15',A,1.8))
add('hatch_off','Ocultar sombreados',group(hatch(),0,0,.75)+cross(18,18,3.7))
add('hatch_toggle','Alternar sombreados',group(hatch(),0,0,.72)+group(refresh(),11,11,.52))

cat='Textos, cotas y medición'
add('text','Texto',textglyph())
add('edit_text','Editar texto',edit(textglyph()))
add('match_text','Igualar texto',group(textglyph(),1,1,.6)+group(textglyph(),10,10,.6)+arrow(10,5,18,5,A,1.4,2.6))
add('align_text','Alinear textos',path('M5 3V21M8 5H21M8 9H15M8 13H19M8 17H14',D)+path('M2 6H5M2 12H5M2 18H5',A,1.35))
add('text_to_line','Ajustar texto a línea',group(textglyph(),2,0,.69)+path('M3 20L21 10',A,1.65))
add('text_horizontal','Texto horizontal',group(textglyph(),3,0,.76)+path('M3 20H21',A,1.65))
add('text_callout','Llamada de texto',path('M9 4H21V12H9ZM12 7H18M12 9.5H16M10 12L5 18H2.5',D)+pts((2.5,18)))
add('title','Título',path('M4 5H20M12 5V17M8 17H16',D,1.8)+path('M3 21H21',A,1.5))
add('title_general','Título general',path('M3 3H21V21H3ZM6 7H18M12 7V15M9 15H15',D,1.5)+path('M6 18H18',A,1.5))
add('number','Numeración',path('M8 4L5 20M18 4L15 20M3.5 9H21M2.5 15H20',D,1.7)+pts((20.5,3),r=1.15))
add('dim','Cota lineal',dim())
add('dim_auto','Acotación automática',group(dim(),0,0,.76)+group(lightning(),11,10,.54))
add('dim_match','Igualar cotas',group(dim(),0,0,.68)+group(dim(),8,10,.65)+arrow(13,5,21,5,A,1.2,2.4))
add('dim_title','Cota de título',dim()+path('M8 16H16M8 19H16',A,1.3))
add('dim_angle','Cota angular',path('M4 20H21M4 20L16 3',D)+path('M13 20A9 9 0 0 0 9.2 12.7',A,1.6)+path('M12 17.8L13 20L15 18.6M7.2 14.4L9.2 12.7L10.6 15',A,1.05))
add('dim_slope','Cota de pendiente',path('M3 19H21V7ZM3 19L21 7',D)+path('M9 14L15 8',A,1.4)+circle(9,8,1.4,A,1.2)+circle(15,14,1.4,A,1.2))
add('length','Longitud',path('M4 17L17 4L21 8L8 21Z',D)+path('M8 13L10 15M11 10L13 12M14 7L16 9',A,1.2))
add('measure_points','Medir entre puntos',double_arrow(4,19,20,5,A)+pts((4,19),(20,5),c=D,r=1.5))
add('measure_sum','Sumar medidas',path('M3 18L8 6L13 18L21 6',D)+pts((3,18),(8,6),(13,18),(21,6))+path('M19 15H15L18 18L15 21H20',A,1.45))
add('measurement_report','Informe de mediciones',paper()+path('M8 10H17M8 14H17M8 18H17M11 10V18',D,1.1)+path('M13 12H17M13 16H17',A,1.2))
add('angle','Ángulo',path('M4 20H21M4 20L15 4',D,1.7)+path('M14 20A10 10 0 0 0 9.7 11.8',A,1.5))
add('divide','Dividir segmento',line(3,12,21,12,D,1.6)+pts((3,12),(9,12),(15,12),(21,12),r=1.4)+path('M9 7V17M15 7V17',A,1.1))
add('arrow_scale','Flecha a escala',arrow(3.5,12,20.5,12,D,1.7,6))
add('arrow_scale_filled','Flecha rellena a escala',arrow(3.5,12,20.5,12,D,1.7,6,True))
add('arrow_scale_curved_filled','Flecha curva rellena a escala',path('M3 19Q3 6 18.5 7',D,1.7)+path('M13.5 3.8L21 7.2L14 11.5Z',D,1.1,D))

cat='Auxiliares, edición y selección'
add('help_axis_x','Auxiliar horizontal X',line(2.5,12,21.5,12,D,1.6,'3 2')+path('M10 5L14 9M14 5L10 9',A,1.5))
add('help_axis_y','Auxiliar vertical Y',line(12,2.5,12,21.5,D,1.6,'3 2')+path('M15.5 5L18.5 9L21.5 5M18.5 9V12',A,1.5))
add('help_2points','Auxiliar por dos puntos',line(2.5,20.5,21.5,3.5,D,1.5,'3 2')+pts((6,17.4),(17.5,7.1),r=1.55))
add('help_circle','Círculo auxiliar',circle(12,12,8.5,D,1.5,dash='2.7 2')+plus(12,12,2,A)+line(12,12,18,6,A,1.3))
add('help_divide2','Dividir entre dos puntos',path('M4 5V19M20 5V19',D,1.45)+path('M9.3 5V19M14.7 5V19',A,1.45,dash='2 2')+pts((4,12),(20,12)))
add('help_through','Auxiliar por elemento',path('M3 18L19 6',D,2.1)+line(2,8,22,17,A,1.45,'3 2')+pts((11,12)))
add('help_parallel','Auxiliar paralela',line(3,7,21,7,D,1.7)+line(3,17,21,17,A,1.6,'3 2')+double_arrow(12,7,12,17,A))
add('help_multi','Auxiliares paralelas múltiples',line(3,4,21,4,D,1.7)+''.join(line(3,y,21,y,A,1.35,'3 2') for y in (9.5,15,20.5)))
add('help_perpendicular','Auxiliar perpendicular',line(3,18,21,18,D,1.7)+line(11,3,11,21,A,1.45,'3 2')+path('M11 14H15V18',A,1.3))
add('help_angle','Auxiliar por ángulo',line(4,20,21,20,D,1.6)+line(4,20,17,3,A,1.5,'3 2')+path('M12 20A8 8 0 0 0 9 13.7',A,1.2))
add('help_percent','Auxiliar por pendiente',line(3,19,21,8,D,1.6,'3 2')+path('M9 4L15 10',A,1.2)+circle(8,7,1.45,A,1.2)+circle(16,7,1.45,A,1.2))
add('help_groups','Grupos de auxiliares',path('M3 4H8M3 4V12M3 12H8M21 12H16M21 12V20M21 20H16',D)+path('M5 6H19M5 10H19M5 14H19M5 18H19',A,1.3,dash='2 2'))
add('help_temporary','Guías temporales',line(3,12,21,12,D,1.4,'3 2')+circle(12,12,6,A,1.45)+path('M12 8V12L15 14',A,1.5))
add('help_visibility','Mostrar u ocultar guías',group(eye(),0,0,.84)+line(3,20,21,20,A,1.4,'3 2'))
add('help_snap','Referencia a guías',line(2.5,12,21.5,12,D,1.45,'3 2')+line(12,2.5,12,21.5,D,1.45,'3 2')+rect(8.5,8.5,7,7,A,1.7))
add('help_delete_one','Borrar una auxiliar',line(3,8,21,8,D,1.4,'3 2')+line(3,15,14,15,A,1.4,'3 2')+cross(18,17,3.3))
add('help_delete','Borrar todas las auxiliares',path('M3 5H21M3 11H21M3 17H21',D,1.4,dash='3 2')+cross(17.5,17.5,4))
add('poly_vertices','Vértices de polilínea',nodes())
add('add_vertex','Añadir vértice',nodes()+plus(13,6,2.5))
add('lines_to_polygon','Convertir líneas en polígono',path('M3 17L6 5M8 5L19 7M20 9L20 18M18 20L5 19',D,1.5)+path('M5 18L7 7L18 9L18 18Z',A,1.3))
add('capture_properties','Capturar propiedades',path('M3 19L5 14L15 4L20 9L10 19ZM13 6L18 11',D)+path('M5 14L10 19M3 21H11',A,1.4))
add('select_attribute','Seleccionar por atributo',path('M3 4H21V20H3Z',D,1.3,dash='2 2')+path('M6 16L10 7L14 16M8 12H12',A,1.5)+path('M16 9H19M16 13H19M16 17H19',D,1.2))
add('hide_eye','Ocultar',eye()+line(3,21,21,3,R,1.9))
add('show_eye','Mostrar',eye())
add('lock_red','Bloquear',rect(5,10,14,11,R,1.8)+path('M8 10V6A4 4 0 0 1 16 6V10M12 14V17',R,1.8)+circle(12,14,1,R,0,R))
add('unlock_blue','Desbloquear',rect(5,10,14,11,A,1.8)+path('M8 10V6A4 4 0 0 1 16 6M16 6V7M12 14V17',A,1.8)+circle(12,14,1,A,0,A))
add('send_to_back','Enviar al fondo',path('M3 4H15V16H3ZM9 10H21V22H9',D,1.4)+arrow(17,3,17,15,A,1.7,3.4))
add('component_create','Crear componente',group(cube(),0,0,.75)+plus(19,18,3.5))
add('component_edit','Editar componente',edit(cube()))
add('place_block','Insertar bloque',group(cube(),0,0,.72)+arrow(21,8,14,15,A,1.7,3))
add('quick_tools','Herramientas rápidas',path('M3.5 5H20.5V20H3.5ZM7 3V7M17 3V7M3.5 9H20.5',D)+group(lightning(),5,8,.55))

cat='Archivos, proyecto y vistas'
add('block_library','Biblioteca de bloques',folder()+group(cube(),6,8,.48))
add('toolbar_biblioteca','Panel de biblioteca de bloques',(folder()+group(cube(),6,8,.48)+pts((18,5),r=1.1)).replace(D,'#7B7D80').replace(A,'#7B7D80'))
add('place_file','Emplazar archivo',group(paper(),-1,0,.83)+arrow(21,15,14,15,A,1.7,3.2)+path('M12 21H22',D,1.35))
add('place_file_scale','Emplazar archivo a escala',group(paper(),-1,0,.81)+double_arrow(12,19,21,10,A)+pts((12,19),(21,10),r=.85))
add('replace_file','Sustituir archivo emplazado',group(paper(),0,0,.72)+group(refresh(),11,11,.51))
add('place_library','Emplazar archivo de biblioteca',group(folder(),0,0,.82)+arrow(21,11,15,18,A,1.6,3))
add('image_clip','Recortar imagen',rect(4,5,16,14,D)+circle(9,9,1.4,A,1.1)+path('M5 16L10 12L13 15L17 11L19 14',D,1.2)+path('M7 2.5V16H21.5M2.5 7H17V21.5',A,1.4))
add('project_files','Archivos de proyecto',path('M3 5H13L18 10V21H3ZM13 5V10H18M7 2.5H16L21 7.5V18',D)+path('M6 13H15M6 17H15',A,1.2))
add('project_file_link','Vincular archivo',group(paper(),-1,0,.72)+group(link(),10,11,.52))
add('project_setup','Configurar proyecto',group(house(),0,0,.75)+path('M14 13H22M14 17H22M14 21H22',A,1.2)+pts((16,13),(20,17),(17,21),r=1.45))
add('project_levels','Niveles del proyecto',stack()+path('M21 3V17',A,1.1)+pts((21,3),(21,8),(21,13),(21,17),r=.9))
add('project_coordination','Coordinar proyecto',rect(3,3,7,7,D)+rect(14,3,7,7,D)+rect(8.5,14,7,7,D)+path('M6.5 10V12H17.5V10M12 12V14',A,1.5))
add('project_sync','Sincronizar / actualizar vistas',group(paper(),0,0,.72)+group(refresh(),10.5,10.5,.55))
add('plant_references','Referencias de planta',stack()+group(link(),9,9,.48))
add('plant_references_visible','Mostrar referencias de planta',group(stack(),0,0,.72)+group(eye(),10,10,.55))
add('plant_references_clear','Retirar referencias de planta',delete(stack()))
add('plant_projections','Proyecciones de planta',path('M3 3H21V8H3ZM5 21H19V16H5Z',D)+path('M6 8V16M12 8V16M18 8V16',A,1.25,dash='2 2'))
add('projection_boundary','Envolvente de proyecciones',path('M4 4H18V12H21V20H9V16H4Z',D,1.3,dash='2 2')+path('M3 13H7V19H13V22H22V10H20',A,1.6))
add('overhead_options','Opciones de proyección superior',path('M3 3H21V7H3ZM5 7V13M12 7V13M19 7V13',D,1.4)+path('M4 15H20M4 19H20',A,1.3)+pts((8,15),(16,19),r=1.5))
add('level_marker','Cota de nivel',level())
add('level_zone','Zona de nivel',path('M3 3H21V21H3ZM3 12H21',D)+path('M6 9H11M7 7L9 9L11 7M13 17H18M14 15L16 17L18 15',A,1.3))
add('level_zone_assign','Asignar zona de nivel',group(rect(3,3,18,18)+line(3,12,21,12),0,0,.75)+arrow(21,8,14,15,A,1.5,3))
add('level_zones_manage','Gestionar zonas de nivel',grid(3,3,18,18,2,2)+path('M5 9H10M14 7H19M5 18H10M14 16H19',A,1.4))
add('level_connections','Conectar niveles',path('M3 5H21M3 19H21M6 5V19M18 5V19',D)+path('M7 18H10V14H13V10H16V6',A,1.6))
add('export_levels_igz','Exportar a IngeTrazo IGZ',group(stack(),0,0,.72)+arrow(13,15,21,7,A,1.7,3.5)+group(cube(),12,12,.42))
add('export_xref_dxf','Exportar referencias a DXF',group(paper(),0,0,.74)+arrow(11,16,21,16,A,1.7,3.5)+path('M15 7H21V12',D,1.25))
add('auto_elevation','Alzados automáticos',elev())
add('auto_section','Secciones automáticas',section())
add('auto_isometric','Isométricas automáticas',cube()+path('M3 12.2L12 17.2L21 12.2M12 12.5V22',A,1.15))
add('auto_views','Generar vistas automáticas',group(elev(),1,1,.45)+group(section(),12,1,.45)+group(cube(),6.5,12,.45))
add('gml_building','GML de edificio',building()+path('M2.5 2.5H6M2.5 2.5V6M21.5 2.5H18M21.5 2.5V6',O,1.45))
add('gml_parcel','GML de parcela',path('M3 17L6 4L17 3L21 15L15 21Z',D)+path('M6 4L15 21M3 17L21 15',O,1.15)+pts((3,17),(6,4),(17,3),(21,15),(15,21),c=O))

cat='Instalaciones, impresión e interfaz'
add('plumbing','Fontanería',path('M4 4H9V10H19V14H9A5 5 0 0 1 4 9ZM9 7H14M11.5 4.5V9.5',D)+path('M17 15C17 17 14.8 18 14.8 19.5A2.2 2.2 0 0 0 19.2 19.5C19.2 18 17 17 17 15Z',A,1.15))
add('drainage','Saneamiento',path('M3 4H9V13H21V19H9A6 6 0 0 1 3 13ZM9 13H21',D)+arrow(11,16,19,16,A,1.25,2.3))
add('imprimir_plus','Impresión avanzada',path('M6 3H18V8H6ZM3 8H21V17H18M6 17H3V8M6 14H18V21H6Z',D)+pts((18,11))+plus(19.5,19,2.8))
add('architecture_help','Ayuda de Arquitectura',circle(12,12,9,D,1.6)+path('M8.5 8.2A3.5 3.5 0 0 1 15.5 8.2C15.5 11 12 11 12 14',A,1.7)+pts((12,17.5),r=1.25))
add('theme_light','Tema claro',circle(12,12,4.5,D,1.6)+''.join(line(12+7*math.cos(a),12+7*math.sin(a),12+9.5*math.cos(a),12+9.5*math.sin(a),A,1.55) for a in [i*math.pi/4 for i in range(8)]))
add('theme_dark','Tema oscuro',path('M16 3A9.2 9.2 0 1 0 21 17A8.3 8.3 0 0 1 16 3Z',D,1.65)+plus(19,5,1.8,A,1.2))
add('flyout_chevron','Indicador de menú desplegable',path('M4 9L12 16L20 9','#6D6660',2.4))

# Only named assets from the plugin are permitted. Generate all original-colour
# variants and a monochrome counterpart for every main icon except the QSS arrow.
primary={p.stem for p in (BASE/'icons').glob('*.svg')}
assert set(ART)==primary|{'toolbar_biblioteca'},(sorted(primary-set(ART)),sorted(set(ART)-primary-{'toolbar_biblioteca'}))
def svg(name,mono=False):
 art=ART[name]
 if mono:
  for c in (D,A,R,G,O):art=art.replace(c,M)
 if name=='flyout_chevron':
  return '<?xml version="1.0" encoding="UTF-8"?>\n<!-- SPDX-License-Identifier: GPL-3.0-or-later; original Arquitectura artwork -->\n<svg xmlns="http://www.w3.org/2000/svg" width="6" height="4" viewBox="0 0 6 4"><path d="M0.7 0.9L3 3.1L5.3 0.9" fill="none" stroke="#6D6660" stroke-width="1" stroke-linecap="round" stroke-linejoin="round"/></svg>\n'
 return f'<?xml version="1.0" encoding="UTF-8"?>\n<!-- SPDX-License-Identifier: GPL-3.0-or-later; original Arquitectura artwork -->\n<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><title>{escape(LABEL[name])}</title><g stroke-linecap="round" stroke-linejoin="round">{art}</g></svg>\n'
for name in primary:
 (ROOT/'icons'/f'{name}.svg').write_text(svg(name),encoding='utf-8')
 if name!='flyout_chevron':(ROOT/'icons/monocromo'/f'{name}.svg').write_text(svg(name,True),encoding='utf-8')
(ROOT/'block_library/icons/toolbar_biblioteca.svg').write_text(svg('toolbar_biblioteca'),encoding='utf-8')
records=[{'name':name,'label':LABEL[name],'category':CATEGORY[name],'monochrome':name not in ('flyout_chevron','toolbar_biblioteca')} for name in ART]
(ROOT.parent/'INDICE_ICONOS.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
print('Distinct symbols:',len(ART),'primary:',len(primary),'SVG files:',len(list(ROOT.rglob('*.svg'))))
