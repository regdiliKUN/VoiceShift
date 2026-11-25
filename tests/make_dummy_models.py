"""Builds tiny ONNX graphs with exactly the IO signature of ContentVec and an RVC-v2
generator (40 kHz). Used only by the test-suite to exercise the full RVC code path
(DirectML session, feature/F0 alignment, sample-rate detection) without real weights."""
from pathlib import Path
import sys

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def contentvec(path: Path):
    w = numpy_helper.from_array((np.random.randn(768, 1, 400) * 0.01).astype(np.float32), "w")
    nodes = [
        helper.make_node("Conv", ["source", "w"], ["c"], strides=[320], kernel_shape=[400]),
        helper.make_node("Transpose", ["c"], ["embed"], perm=[0, 2, 1]),  # [1,T,768]
    ]
    g = helper.make_graph(
        nodes, "contentvec",
        [helper.make_tensor_value_info("source", TensorProto.FLOAT, [1, 1, "N"])],
        [helper.make_tensor_value_info("embed", TensorProto.FLOAT, [1, "T", 768])], [w])
    m = helper.make_model(g, opset_imports=[helper.make_opsetid("", 18)]); m.ir_version = 9; onnx.save(m, path)


def rvc(path: Path, up: int = 400):
    # audio = tile(sin-ish(pitchf) + mean(phone), up) -> [1,1,T*up]
    c = lambda n, v, dt=np.float32: numpy_helper.from_array(np.array(v, dtype=dt), n)
    nodes = [
        helper.make_node("ReduceMean", ["phone", "ax"], ["m"], keepdims=0),          # [1,T]
        helper.make_node("Mul", ["pitchf", "k"], ["pk"]),
        helper.make_node("Sin", ["pk"], ["s"]),
        helper.make_node("Add", ["m", "s"], ["a"]),
        helper.make_node("Mul", ["a", "amp"], ["b"]),
        helper.make_node("Unsqueeze", ["b", "ax2"], ["u"]),                         # [1,T,1]
        helper.make_node("Tile", ["u", "reps"], ["t"]),                              # [1,T,up]
        helper.make_node("Reshape", ["t", "shape"], ["audio"]),                      # [1,1,T*up]
    ]
    inits = [c("ax", [2], np.int64), c("k", 0.01), c("amp", 0.3), c("ax2", [2], np.int64),
             c("reps", [1, 1, up], np.int64), c("shape", [1, 1, -1], np.int64)]
    ins = [
        helper.make_tensor_value_info("phone", TensorProto.FLOAT, [1, "T", 768]),
        helper.make_tensor_value_info("phone_lengths", TensorProto.INT64, [1]),
        helper.make_tensor_value_info("pitch", TensorProto.INT64, [1, "T"]),
        helper.make_tensor_value_info("pitchf", TensorProto.FLOAT, [1, "T"]),
        helper.make_tensor_value_info("ds", TensorProto.INT64, [1]),
        helper.make_tensor_value_info("rnd", TensorProto.FLOAT, [1, 192, "T"]),
    ]
    g = helper.make_graph(nodes, "rvc", ins,
                          [helper.make_tensor_value_info("audio", TensorProto.FLOAT, [1, 1, "L"])], inits)
    m = helper.make_model(g, opset_imports=[helper.make_opsetid("", 18)]); m.ir_version = 9; onnx.save(m, path)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    (root / "rvc").mkdir(parents=True, exist_ok=True)
    (root / "contentvec").mkdir(parents=True, exist_ok=True)
    contentvec(root / "contentvec" / "vec-768-layer-12.onnx")
    rvc(root / "rvc" / "TestVoice.onnx")
    print("ok", root)
