"""Operator-configured static CPU graph subprocess. No network or application secrets."""
import hashlib
import json
from pathlib import Path
import resource
import sys
import time
import numpy as np
from PIL import Image
import onnx
import onnxruntime as ort
from image_codec import decode, png


def split_sampling_channels(model):
    """Tile the pinned decoder's 7x7 bilinear sampling without changing its arithmetic."""
    # The four original gathers each materialize 64 * 49 * 256 * 256 float32s (784 MiB).
    # Sampling is independent across channels. Rejoin them in order before the convolution.
    graph = model.graph
    prefix = '/decoder/decoder_block1/dec_att/aspp_deforms.2/atrous_conv/'
    nodes = {n.name[len(prefix):]: n for n in graph.node if n.name.startswith(prefix)}
    names = {'Sum', 'Mul_9', 'Reshape_19', 'Transpose_8', 'Reshape_20'}
    for i in range(4):
        names.update(['GatherND' + (f'_{i}' if i else ''), f'Transpose_{i*2+1}',
                      f'Reshape_{8+3*i}', f'Mul_{5+i}'])
    block = [n for n in graph.node if n.name.startswith(prefix) and n.name[len(prefix):] in names]
    if len(block) != len(names) or block[-1].name != prefix + 'Reshape_20':
        raise ValueError('Unexpected sampling subgraph')
    channels = 8
    slices = [prefix + f'chunk{i}' for i in range(64 // channels)]
    # All four neighbors use the same transposed feature map with different indices.
    source = nodes['Transpose'].output[0]
    transposes = [nodes[f'Transpose_{i}'] for i in (2, 4, 6)]
    if any(n.input != nodes['Transpose'].input or n.attribute != nodes['Transpose'].attribute
           for n in transposes):
        raise ValueError('Unexpected sampling input')
    tiled = [onnx.helper.make_node('Split', [source], slices, axis=4)]
    constants = {n.output[0]: n for n in graph.node if n.op_type == 'Constant'}
    shapes = {}
    for n in block:
        if n.op_type == 'Reshape':
            shape = onnx.numpy_helper.to_array(constants[n.input[1]].attribute[0].t).copy()
            if np.count_nonzero(shape == 64) != 1:
                raise ValueError('Unexpected channel dimension')
            shape[shape == 64] = channels
            shapes[n.input[1]] = n.input[1] + '_tile'
            graph.initializer.append(onnx.numpy_helper.from_array(shape, shapes[n.input[1]]))
    outputs = []
    for part in slices:
        remap = dict(shapes)
        for original in block:
            node = onnx.NodeProto()
            node.CopyFrom(original)
            node.name = part + '/' + original.name[len(prefix):]
            node.input[:] = [remap.get(key, key) for key in original.input]
            if node.op_type == 'GatherND':
                node.input[0] = part
            node.output[0] = node.name + '_out'
            remap[original.output[0]] = node.output[0]
            tiled.append(node)
        outputs.append(tiled[-1].output[0])
    tiled.append(onnx.helper.make_node('Concat', outputs, [block[-1].output[0]], axis=1))
    removed = {n.name for n in block}
    updated = []
    for n in graph.node:
        if n.name == block[-1].name:
            updated.extend(tiled)
        elif n.name not in removed:
            updated.append(n)
    del graph.node[:]
    graph.node.extend(updated)


def main(request_file, output_folder):
    started = time.perf_counter()
    # Bound virtual address space, not a claim about RSS or production capacity.
    # macOS does not expose a settable RLIMIT_AS like Linux.
    if sys.platform != 'darwin':
        resource.setrlimit(resource.RLIMIT_AS, (32 * 1024**3, 32 * 1024**3))
    request = json.loads(Path(request_file).read_text())
    output = Path(output_folder)
    lock = request['lock']; folder = Path(request['assets'])
    model_path, config_path = folder / 'model.onnx', folder / 'preprocessor_config.json'
    if model_path.is_symlink() or config_path.is_symlink():
        raise ValueError('Model assets must be fixed regular files')
    data = model_path.read_bytes(); config_data = config_path.read_bytes()
    if len(data) != lock['bytes'] or hashlib.sha256(data).hexdigest() != lock['sha256'] or hashlib.sha256(config_data).hexdigest() != lock['processor_sha256']:
        raise ValueError('Fixed model asset mismatch')
    if dict(onnx=onnx.__version__, onnxruntime=ort.__version__, numpy=np.__version__) != request['versions']:
        raise ValueError('Fixed runtime dependency mismatch')
    graph = onnx.load_model_from_string(data)
    if graph.functions or any(t.data_location == onnx.TensorProto.EXTERNAL or t.external_data for t in graph.graph.initializer) or any(n.domain not in {'', 'ai.onnx'} for n in graph.graph.node):
        raise ValueError('External tensors and custom graph domains are unavailable')
    del data
    split_sampling_channels(graph)
    onnx.checker.check_model(graph)
    data = graph.SerializeToString()
    del graph
    ort.disable_telemetry_events()
    options = ort.SessionOptions(); options.intra_op_num_threads = 4; options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL; options.log_severity_level = 3
    # Each process serves one image. Do not retain intermediate buffers for another run.
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    session = ort.InferenceSession(data, sess_options=options, providers=['CPUExecutionProvider']); del data
    inputs, outputs = session.get_inputs(), session.get_outputs()
    if session.get_providers() != ['CPUExecutionProvider'] or len(inputs) != 1 or inputs[0].name != 'input_image' or inputs[0].shape != [1,3,1024,1024] or inputs[0].type != 'tensor(float)' or len(outputs) != 1 or outputs[0].name != 'output_image' or outputs[0].shape != [1,1,1024,1024] or outputs[0].type != 'tensor(float)':
        raise ValueError('Fixed model interface mismatch')
    session_ready = time.perf_counter()
    item = decode(Path(request['source']).read_bytes())
    if item.source_sha256 != request['source_sha256']:
        raise ValueError('Fixed image input mismatch')
    rgb = Image.alpha_composite(Image.new('RGBA', item.image.size, (255,255,255,255)), item.image).convert('RGB')
    config = json.loads(config_data)
    rgb = rgb.resize((config['size']['width'], config['size']['height']), Image.Resampling.BILINEAR)
    array = np.asarray(rgb, dtype=np.float32) * np.float32(config['rescale_factor'])
    array = (array - np.asarray(config['image_mean'], dtype=np.float32)) / np.asarray(config['image_std'], dtype=np.float32)
    tensor = np.ascontiguousarray(array.transpose(2,0,1)[None], dtype=np.float32)
    if tensor.shape != (1,3,1024,1024) or not np.isfinite(tensor).all():
        raise ValueError('Invalid input tensor')
    inference_started = time.perf_counter()
    logits = session.run(['output_image'], {'input_image':tensor})[0]
    inference_seconds = time.perf_counter() - inference_started
    if logits.dtype != np.float32 or logits.shape != (1,1,1024,1024) or not np.isfinite(logits).all():
        raise ValueError('Invalid model output')
    low = Image.fromarray(((1 / (1 + np.exp(-np.clip(logits[0,0], -80,80)))) * 255).astype(np.uint8)).resize(item.image.size, Image.Resampling.BILINEAR)
    original_alpha = np.asarray(item.image.getchannel('A'), dtype=np.uint8)
    alpha = (np.asarray(low, dtype=np.float32) * original_alpha.astype(np.float32) / 255).astype(np.uint8)
    rgba = np.asarray(item.image).copy(); rgba[:,:,3] = alpha; rgba[alpha == 0,:3] = 0
    (output/'transparent.png').write_bytes(png(Image.fromarray(rgba)))
    (output/'alpha.png').write_bytes(png(Image.fromarray(alpha)))
    observation = dict(algorithm='birefnet-lite-fixed-cpu-v1', provider='CPUExecutionProvider', threads=4,
        source_sha256=item.source_sha256, model_sha256=lock['sha256'], inference_seconds=inference_seconds,
        load_seconds=session_ready-started, total_seconds=time.perf_counter()-started,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // (1024 if sys.platform == 'darwin' else 1),
        runtime_versions=request['versions'], logit_min=float(logits.min()), logit_max=float(logits.max()),
        review_required=True, calibrated_confidence=None, natural_alpha_ground_truth=False)
    (output/'observation.json').write_text(json.dumps(observation, allow_nan=False))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
