"""Trusted host facade for existing domain code. Never accepts generated code."""
import re


class Node:
    def __init__(self,native,path):self.native,self.path=native,path
    def __getattr__(self,name):
        if name.startswith('_') or not re.fullmatch('[a-z][a-z0-9_]*',name):raise AttributeError(name)
        return Node(self.native,self.path+'.'+name)
    def get_state(self):
        return self.native.host('import json\nprint("UNLOCK_RESULT="+json.dumps('+self.path+'.get_state()))\n')['value']
    def is_active(self):
        return self.native.host('import json\nprint("UNLOCK_RESULT="+json.dumps('+self.path+'.is_active()))\n')['value']
    def set_state(self,value):
        if self.path!='solver.settings.setup.boundary_conditions.perforated_wall.setup_method':
            raise ValueError('HOST_SETTING_NOT_ALLOWED')
        return self.native.host('import json\n'+self.path+'.set_state('+repr(value)+')\nprint("UNLOCK_RESULT=true")\n',mutates=True)
    def __call__(self,**kwargs):
        if self.path!='solver.settings.setup.boundary_conditions.perforated_wall.read_input_file' or set(kwargs)!={'file_name'}:
            raise ValueError('HOST_COMMAND_NOT_ALLOWED')
        from .authorization import safe_path
        safe_path(self.native.workspace,kwargs['file_name'],exists=True)
        return self.native.host('import json\n'+self.path+'(file_name='+repr(kwargs['file_name'])+')\nprint("UNLOCK_RESULT=true")\n',mutates=True)


class SolverProxy:
    def __init__(self,native):self.native=native;self.settings=Node(native,'solver.settings')
    def rp_vars(self,name):
        if name not in {'perforated/model-setup-valid?','perforated/model-on?'}:raise ValueError('RP_QUERY_NOT_ALLOWED')
        return self.native.host('import json\nprint("UNLOCK_RESULT="+json.dumps(solver.rp_vars('+repr(name)+')))\n')['value']
    def mesh(self,surface):
        code=('import json\nfrom ansys.fluent.core.fields.field_data_interfaces import SurfaceFieldDataRequest,SurfaceDataType\n'
              'd=solver.fields.field_data.get_field_data(SurfaceFieldDataRequest(surfaces=['+repr(surface)+'],data_types=[SurfaceDataType.Vertices,SurfaceDataType.FacesConnectivity,SurfaceDataType.FacesNormal]))['+repr(surface)+']\n'
              'print("UNLOCK_RESULT="+json.dumps({"vertices":d.vertices.reshape((-1,3)).tolist(),"faces":[f.tolist() for f in d.connectivity],"normals":d.face_normals.reshape((-1,3)).tolist()}))\n')
        mesh=self.native.host(code)['value']
        if not mesh['faces'] or len(mesh['faces'])>200000 or len(mesh['vertices'])>400000:raise ValueError('MESH_SIZE_LIMIT')
        return mesh
