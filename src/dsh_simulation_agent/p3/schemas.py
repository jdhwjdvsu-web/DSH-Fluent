"""JSON Schema contracts; semantics/finite-number checks are independently tested."""
NUMBER = {'type': 'number'}
ROW = {'type': 'object', 'properties': {'azimuth': NUMBER, 'elevation': NUMBER, 'unit': {'enum': ['deg', 'rad']}},
       'required': ['azimuth', 'elevation', 'unit']}
SCHEMAS = {
    'B': {
        'input_schema': {'type': 'object', 'properties': {'angles': {'type': 'array', 'items': ROW}}, 'required': ['angles']},
        'output_schema': {'type': 'object', 'properties': {
            'vectors': {'type': 'array', 'items': {'type': 'object', 'properties': {axis: NUMBER for axis in 'xyz'}, 'required': ['x', 'y', 'z']}},
            'semantic': {'const': 'BOUNDARY_DIRECTION_PROXY'}, 'geometry_changed': {'const': False}},
            'required': ['vectors', 'semantic', 'geometry_changed']},
    },
    'C': {
        'input_schema': {'type': 'object', 'properties': {'angle': NUMBER, 'unit': {'enum': ['deg', 'rad']}}, 'required': ['angle', 'unit']},
        'output_schema': {'type': 'object', 'properties': {'angle_deg': NUMBER}, 'required': ['angle_deg']},
    },
}
