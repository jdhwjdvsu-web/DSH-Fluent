"""A large native field artifact must produce a bounded, readable PDF."""
import json
import re
import subprocess
import sys
import ast
import math
from pathlib import Path


def test_native_arrays_stay_in_artifacts_not_unbreakable_pdf_cells(tmp_path):
    root=Path(__file__).resolve().parents[1]
    assets=json.loads((root.parent/'runtime-assets.json').read_text()) if (root.parent/'runtime-assets.json').exists() else {}
    python=assets.get('report_python',sys.executable)
    capture={'status':'COMPLETE','history':{'complete':True,'records':[]},'field_snapshots':[{
        'actual_added':1000,'native_iteration':3500,'native_fields':{'status':'OFFLINE_FIXTURE',
        'outlets':[{'name':'OFFLINE_OUTLET','mass_out':.01,'mass_in':.001,'static_enthalpy_out':1.2,
                    'raw_face_mass':[.001]*10000,'raw_face_enthalpy':[100.]*10000,
                    'raw_face_area_vectors':[1.]*30000,'postprocessed_face_enthalpy':[100.]*10000}],
        'heater_walls':[{'name':'OFFLINE_WALL','outward_heat_rate':1.,'face_heat_flux':[1.]*10000}],
        'hotspots':{'temperature_K':330.,'cells':[{'cell_id':1,'center_m':[0.,0.,0.]}]}}}]}
    report={'task_id':'OFFLINE_PDF_LAYOUT_FIXTURE','generated_at':'OFFLINE','identity':{},
        'scientific_configuration':{'plan_object':{},'reviews':{}},'calculation_parameters':{},'budget':{},
        'monitor':{'points':[],'jobs':[{'job_id':'OFFLINE_JOB','result':{'diagnostic_capture':capture}}]},
        'temperature_results':{},'gate':[{'passed':True,'diagnostic_capture':capture}],'verification':{},
        'diagnostics':[{'job_id':'OFFLINE_JOB','diagnostic_capture':capture}],
        'completeness':{'note':'OFFLINE layout test. No solver, Job or approval exists.'}}
    source=tmp_path/'fixture.json';output=tmp_path/'layout.pdf'
    source.write_text(json.dumps(report),encoding='utf8')
    run=subprocess.run([python,'-I','-B',str(root/'scripts/render_task_report.py'),str(source),str(output)],capture_output=True,timeout=60)
    assert run.returncode==0,run.stderr.decode(errors='replace')
    pdf=output.read_bytes();assert pdf.startswith(b'%PDF-') and len(pdf)<200000
    pages=len(re.findall(rb'/Type\s*/Page\b',pdf));assert 1<=pages<=12,pages
    assert len(report['gate'][0]['diagnostic_capture']['field_snapshots'][0]['native_fields']['outlets'][0]['raw_face_mass'])==10000


def plot_projection():
    # Execute this pure projection without importing optional ReportLab packages.
    path=Path(__file__).resolve().parents[1]/'scripts/render_task_report.py'
    function=next(n for n in ast.parse(path.read_text(encoding='utf8')).body if isinstance(n,ast.FunctionDef) and n.name=='measured_series')
    scope={'math':math};exec(compile(ast.Module(body=[function],type_ignores=[]),str(path),'exec'),scope)
    return scope['measured_series']


def test_pdf_plots_late_windows_and_complete_history_without_diagonals():
    series=plot_projection()
    def point(n):return {'job_id':'OFFLINE_JOB','added_iteration':n,'sample_scope':'current_job','temperatures':{'T':{'value':327+n*.001}}}
    rows=[point(n) for n in range(800,1001)]+[point(n) for n in range(1,1501)]
    result=series(rows,'temperatures')['T'];assert len(result)==1
    assert [p[0] for p in result[0]]==list(range(1,1501))
    assert len(rows)==1701
    assert series([point(1),point(3)],'temperatures')['T']==[[(1,327.001)],[(3,327.003)]]


def test_pdf_rejects_cross_job_history_and_does_not_average_conflicts():
    import pytest
    series=plot_projection()
    point=lambda job,value:{'job_id':job,'added_iteration':1,'sample_scope':'current_job','temperatures':{'T':{'value':value}}}
    with pytest.raises(ValueError,match='MIXED_JOB'):series([point('a',327),point('b',327)],'temperatures')
    assert series([point('a',327),point('a',328),point('a',327)],'temperatures')=={}
