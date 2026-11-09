"""Render a server-generated evidence snapshot with the configured PDF runtime."""
import json
import math
from pathlib import Path
import sys
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, CondPageBreak
from reportlab.graphics.shapes import Drawing, Line, String, PolyLine, Circle, Polygon


def measured_series(samples,field,log=False):
    """Plot measured iterations, never cursor arrival order or mixed Jobs."""
    if len({s['job_id'] for s in samples if s.get('job_id')})>1:
        raise ValueError('MIXED_JOB_CHART_REJECTED')
    grouped={}
    for sample in samples:
        x=sample.get('added_iteration')
        if type(x) is not int or x<=0 or sample.get('sample_scope')!='current_job':continue
        for name,value in sample.get(field,{}).items():
            y=value.get('value') if isinstance(value,dict) else value
            y=y if type(y) in (float,int) and math.isfinite(y) and (not log or y>0) else None
            rows=grouped.setdefault(name,{})
            if x not in rows:rows[x]=(y,False)
            elif not rows[x][1] and y is not None:
                old=rows[x][0]
                rows[x]=(None,True) if old is not None and not math.isclose(old,y,rel_tol=1e-12,abs_tol=1e-12) else (y,False)
    series={}
    for name,rows in grouped.items():
        segments=[];segment=[];previous=None
        for x,(y,conflict) in sorted(rows.items()):
            if y is None or conflict:
                if segment:segments.append(segment)
                segment=[];previous=None;continue
            if previous is not None and x-previous>1:
                if segment:segments.append(segment)
                segment=[]
            segment.append((x,math.log10(y) if log else y));previous=x
        if segment:segments.append(segment)
        if segments:series[name]=segments
    return series


def render(value,path):
    pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
    styles=getSampleStyleSheet()
    for s in styles.byName.values():s.fontName='STSong-Light'
    styles.add(ParagraphStyle(name='CellText',fontName='STSong-Light',fontSize=8,leading=11,wordWrap='CJK',splitLongWords=True))
    body=[]
    def paragraph(text,style='BodyText'):return Paragraph(escape(str(text)),styles[style])
    def heading(text):body.extend([CondPageBreak(140),Spacer(1,12),paragraph(text,'Heading2')])
    def table(items):
        rows=[[paragraph('Field','CellText'),paragraph('Recorded value','CellText')]]
        for key,item in items:
            if item is None:item='NOT_AVAILABLE'
            text=json.dumps(item,ensure_ascii=False,sort_keys=True) if isinstance(item,(dict,list)) else str(item)
            # Long hashes/paths wrap in the cell instead of spilling out.
            rows.append([paragraph(key,'CellText'),paragraph(text,'CellText')])
        t=Table(rows,colWidths=[125,370],repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e7eef5')),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,0),.6,colors.HexColor('#8294a6')),
            ('BOTTOMPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),6)]))
        body.append(t)
    def flatten(item,prefix=''):
        if isinstance(item,dict):
            for k,v in item.items():yield from flatten(v,(prefix+'.' if prefix else '')+str(k))
        elif isinstance(item,list):
            if not item:yield prefix,'NOT_AVAILABLE'
            for i,v in enumerate(item):yield from flatten(v,prefix+'['+str(i)+']')
        else:yield prefix,'NOT_AVAILABLE' if item is None else item
    closeouts=value.get('fixed_grid_closeouts',[])
    refined=any(g.get('design') in {'REFINED_GRID','LOCAL_GRID'} for g in closeouts)
    grid_jobs={j['job_id']:j for grid in closeouts for j in grid.get('jobs',[])}
    title=('DSH-Fluent 角度加密寻优 / Refined angle grid' if refined else
           'DSH-Fluent 五点科研复盘 / Fixed grid closeout' if closeouts else 'DSH-Fluent 实验报告 / Experiment report')
    body.extend([paragraph(title,'Title'),paragraph(value['task_id']),paragraph(value['generated_at']),Spacer(1,10),paragraph(value['completeness']['note'])])
    for grid in closeouts:
        heading('固定点温度比较与独立复算 / Observed ranking and repeatability')
        table((k,grid.get(k)) for k in ('status','campaign_id','execution_id','compiled_plan_sha256',
                                       'independent_repeatability','improvement_status','improvement_verified'))
        body.append(paragraph('排名仅适用于本次固定采样。ΔT = 本点 Tmax − 基线 Tmax。观测降幅 = −ΔT / 基线绝对温度（K）× 100%。'))
        table((str(p['rank'])+' · '+p['name'],
               f"{p['angles_deg'][0]:+g}° / {p['angles_deg'][1]:+g}°"
               f"    Tmax {p['tmax_K']:.6f} K    ΔT {p['delta_tmax_K']:+.6f} K    {p['reduction_pct_of_baseline_K']:+.5f}%")
              for p in grid['ranking'])
        body.append(paragraph('BEST_VERIFIED 表示同一候选从原始初场独立复算通过 Gate 和原容差。正式改善验证另列。'))
        if grid.get('improvement'):
            heading('同求解策略的改善验证 / Improvement evidence')
            table(grid['improvement'].items())
        samples=grid.get('response_samples',grid['ranking'])
        if grid.get('response_surface') and samples:
            response=grid['response_surface']
            heading('入口角度温度响应 / Measured response and fitted contours')
            body.append(paragraph('颜色从蓝到红对应合格实测 Tmax 由低到高。菱形表示复用实测，圆形表示本轮新测。右侧曲线为二次拟合等高线。'))
            graphic=Drawing(490,238)
            lo=min(p['tmax_K'] for p in samples);hi=max(p['tmax_K'] for p in samples)
            (x0,x1),(y0,y1)=response.get('bounds_deg',((-45,45),(-45,45)))
            for offset, fitted in ((0,False),(245,True)):
                x=lambda a:offset+38+(a-x0)*171/(x1-x0)
                y=lambda a:37+(a-y0)*171/(y1-y0)
                graphic.add(String(offset+38,224,'Quadratic fit only' if fitted else 'Measured Tmax (K)',fontSize=9))
                for i in range(5):
                    tx=x0+(x1-x0)*i/4
                    ty=y0+(y1-y0)*i/4
                    graphic.add(Line(x(tx),y(y0),x(tx),y(y1),strokeColor=colors.lightgrey))
                    graphic.add(Line(x(x0),y(ty),x(x1),y(ty),strokeColor=colors.lightgrey))
                    graphic.add(String(x(tx),24,f'{tx:.4g}',fontSize=7,textAnchor='middle'))
                    graphic.add(String(offset+34,y(ty)-3,f'{ty:.4g}',fontSize=7,textAnchor='end'))
                graphic.add(String(offset+93,10,'plus angle (deg)',fontSize=8))
                graphic.add(String(offset+3,213,'minus angle',fontSize=7))
                if fitted:
                    for item in response.get('contours',[]):
                        for a,b in item['segments']:
                            graphic.add(Line(x(a[0]),y(a[1]),x(b[0]),y(b[1]),strokeColor=colors.HexColor('#66798d')))
                for p in samples:
                    a,b=p['angles_deg'];px,py=x(a),y(b)
                    ratio=(p['tmax_K']-lo)/max(hi-lo,1e-9)
                    fill=colors.Color(.14+.73*ratio,.32-.09*ratio,.75-.59*ratio)
                    if p['source']=='REUSED_MEASURED':
                        graphic.add(Polygon([px-4,py,px,py+4,px+4,py,px,py-4],fillColor=fill,strokeColor=colors.white))
                    else:
                        graphic.add(Circle(px,py,3.8,fillColor=fill,strokeColor=colors.white))
            body.append(graphic)
            table((k,v) for k,v in response.items() if k!='contours')
        heading('状态来源与辅助证据 / Evidence scope')
        table((k,grid.get(k)) for k in ('association_status','temperature_comparability','particle_diagnostic_scope'))
        body.append(paragraph('Case/Data 关联依据各 Job 的受控成对加载回执。原生直接会话身份不可用时保留该状态。目录模型的整体物理有效性和新执行就绪性均未由本轮结果独立验证。'))
        body.append(paragraph('残差用于各 Job 的原 Gate。记录未包含原生归一化配置，残差幅值跨点可比性未证实。粒子质量核算超出本次热学证据范围，原生 DPM 开关未核验。'))
        body.append(paragraph('本轮采集使用 Fluent 原生 report_files。仅原生字段快照适配使用 native_profile_sha256。未配置该适配时，该哈希不适用。'))
        for j in grid.get('jobs',[]):
            table([(j['job_id'],{k:v for k,v in j.items() if k not in {'job_id','native_profile_sha256'}})])
    heading('1. 模型、Case/Data 身份与任务 / Identity')
    if value.get('execution_version'):
        details={k:v for k,v in (value.get('execution_version_details') or {}).items() if k!='plan_object'}
        if details.get('legacy') is True:
            body.append(paragraph('legacy: 标识初次执行取自原审阅草案的版本投影。Execution ID 对应批准计划，Campaign ID 取自持久化执行清单。'))
        table(flatten({'execution_version':value['execution_version'],'execution_version_details':details}))
    identity=dict(value['identity'])
    if value.get('execution_version') and 'goal' in identity:identity['original_task_goal']=identity.pop('goal')
    if closeouts:
        body.append(paragraph('以下模型字段来自任务绑定时的目录快照。运行证据见前述状态来源。'))
    table(flatten(identity))
    heading('2. 科学配置与三次科研审批 / Scientific configuration')
    scientific=value['scientific_configuration']
    table(flatten(scientific.get('plan_object') or {'status':'NOT_AVAILABLE'}))
    table((stage,{'status':v['status'],'review':v.get('review')}) for stage,v in scientific['reviews'].items())
    heading('3. 计算参数与预算 / Parameters and budget')
    table(flatten(value['calculation_parameters']));table(flatten(value['budget']))
    heading('4. 真实迭代曲线 / Recorded iteration curves')
    points=[p for p in value['monitor']['points'] if p.get('sample_scope')=='current_job' and (p.get('added_iteration') or 0)>0]
    if not points:body.append(paragraph('NOT_AVAILABLE - 当前任务尚无真实迭代样本。'))
    def chart(samples,title,field,log=False):
        series=measured_series(samples,field,log)
        if not series:return
        all_values=[p for segments in series.values() for rows in segments for p in rows]
        xmin=min(p[0] for p in all_values);xmax=max(p[0] for p in all_values)
        ymin=min(p[1] for p in all_values);ymax=max(p[1] for p in all_values)
        d=Drawing(510,250);left,bottom,w,h=58,45,425,160
        d.add(String(left,233,title,fontName='Helvetica',fontSize=9))
        d.add(Line(left,bottom,left+w,bottom,strokeColor=colors.grey));d.add(Line(left,bottom,left,bottom+h,strokeColor=colors.grey))
        for i in range(5):
            y=ymin+(ymax-ymin)*i/4
            d.add(String(2,bottom+h*i/4,('%.2g'%(10**y)) if log else ('%.6g'%y),fontSize=7))
        d.add(String(left,bottom-14,str(xmin),fontSize=8));d.add(String(left+w-20,bottom-14,str(xmax),fontSize=8))
        palette=[colors.HexColor(c) for c in ['#126ab3','#dc6135','#279568','#925baa','#a18425','#b54a73','#4c8c9b']]
        for i,(name,segments) in enumerate(series.items()):
            for rows in segments:
                coords=[]
                for x,y in rows:coords.extend([left+(x-xmin)/max(xmax-xmin,1)*w,bottom+(y-ymin)/max(ymax-ymin,1e-12)*h])
                if len(coords)>2:d.add(PolyLine(coords,strokeColor=palette[i%len(palette)],strokeWidth=.7))
                else:d.add(Line(coords[0]-1,coords[1],coords[0]+1,coords[1],strokeColor=palette[i%len(palette)]))
            d.add(String(left+(i%3)*145,18-(i//3)*9,name[:30],fontName='STSong-Light',fontSize=6,fillColor=palette[i%len(palette)]))
        body.append(d)
    for job in value['monitor']['jobs']:
        jid=job['job_id'];samples=[p for p in points if p['job_id']==jid]
        body.append(paragraph(jid+' / '+str(job.get('trial_id'))))
        chart(samples,'Residuals (log scale) / added iteration','residuals',True)
        chart(samples,'Temperature / added iteration (recorded report units)','temperatures')
        table((k,job.get(k)) for k in ('worker_state','started_at','updated_at','finished_at','iterations','objective_value','result_sha256'))
    for diagnostic in value.get('diagnostic_experiments',[]):
        heading('单点诊断 / Single-point diagnostic - not an optimum')
        table((key,diagnostic.get(key)) for key in ('experiment_mode','diagnostic_status','native_initial','approved_target','native_readback','numerical_readback','gate'))
    for grid in value.get('fixed_grid_experiments',[]):
        heading('Courant 0.5 固定点比较 / Fixed grid comparison')
        table((p['name'],{k:p[k] for k in ('parameters','qualification','objective_value','tavg_K','iterations_actual','elapsed_seconds','historical_provenance') if k in p})
              for p in grid['points'])
        table((key,grid.get(key)) for key in ('best_status','best_params','best_value','verification'))
    heading('5. 温度结果、Gate 与独立复算 / Results, Gate and verification')
    table(flatten(value.get('temperature_results') or {'status':'NOT_AVAILABLE'}))
    table((j['job_id'],(j.get('result') or {}).get('reports',{})) for j in value['monitor']['jobs'])
    # Full face arrays remain in the immutable Job artifact. They must not be
    # expanded into tens of thousands of PDF rows or one unbreakable cell.
    table(flatten([{k:v for k,v in row.items() if k!='diagnostic_capture'} for row in value['gate']]
                  if isinstance(value['gate'],list) else value['gate']))
    table(flatten(value['verification']))
    for job in value['monitor']['jobs']:
        capture=(job.get('result') or {}).get('diagnostic_capture')
        if not capture:continue
        heading('原生诊断采集 / Native diagnostic capture - '+job['job_id'])
        capture_details={k:v for k,v in capture.items() if k not in {'history','field_snapshots'}}
        if grid_jobs.get(job['job_id'],{}).get('native_profile_status')=='NOT_APPLICABLE_REPORT_FILES_ONLY':
            provenance=dict(capture_details['provenance'])
            provenance.pop('native_profile_sha256',None)
            capture_details['provenance']=provenance|{'native_profile_status':'NOT_APPLICABLE_REPORT_FILES_ONLY'}
        table(flatten(capture_details))
        history=capture.get('history') or {}
        table(flatten({'history':{k:v for k,v in history.items() if k!='records'},'record_count':len(history.get('records',[]))}))
        if capture.get('field_snapshots'):
            body.append(paragraph('出口、壁面与热点数据采用分段末端快照。分向以向外面通量为正。静焓乘积仅用于辅助诊断，其与求解器能量输运的等价性尚未验证。原始逐面数组见 Job 的 result.json 与 capture-manifest.json。'))
        for snapshot in capture.get('field_snapshots',[]):
            heading('段末快照 / Segment-end snapshot: added '+str(snapshot.get('actual_added')))
            fields=snapshot.get('native_fields') or {}
            table(flatten({k:v for k,v in snapshot.items() if k!='native_fields'}))
            table(flatten({k:v for k,v in fields.items() if k not in {'outlets','heater_walls','hotspots','units'}}))
            table(flatten({'units':fields.get('units')}))
            for outlet in fields.get('outlets',[]):
                table(flatten({k:v for k,v in outlet.items() if not k.startswith('raw_face_') and k!='postprocessed_face_enthalpy'}))
            for wall in fields.get('heater_walls',[]):
                table(flatten({k:v for k,v in wall.items() if k!='face_heat_flux'}))
            table(flatten({'hotspots':fields.get('hotspots') or {'status':'NOT_AVAILABLE'}}))
    heading('6. 失败诊断与完整性 / Diagnostics and completeness')
    for row in value['diagnostics']:
        table(flatten({k:v for k,v in row.items() if k not in {'solver_diagnostics','diagnostic_capture'}}))
    for row in value['diagnostics']:
        diagnostics=row.get('solver_diagnostics') or {}
        table((k,v) for k,v in diagnostics.items() if k not in {'residual_rows','dpm_events'})
    table(flatten(value['completeness']))
    def footer(canvas,doc):
        canvas.setFont('Helvetica',8);canvas.setFillColor(colors.grey)
        canvas.drawString(42,24,'DSH-Fluent | Evidence snapshot');canvas.drawRightString(553,24,str(doc.page))
    SimpleDocTemplate(str(path),pagesize=A4,rightMargin=42,leftMargin=42,topMargin=36,bottomMargin=42,title='DSH-Fluent experiment report').build(body,onFirstPage=footer,onLaterPages=footer)


if __name__=='__main__':render(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')),Path(sys.argv[2]))
