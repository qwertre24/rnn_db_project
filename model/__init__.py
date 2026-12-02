"""model 包。

为什么显式声明为常规包（而不是省略本文件的命名空间包）：
直接运行 `python model/train.py` 时，sys.path 里会同时出现
项目根 与 `项目根/model`，`import model` 会先命中 `model/model.py`
（被当成普通模块），于是 `from model.model import ...` 报
"ModuleNotFoundError: No module named 'model.model'; 'model' is not a package"。
补上本文件后，项目根下的 `model/` 是常规包，优先级高于 `model/model.py`，
`python model/train.py`、`python model/predict.py` 都能直接跑。
"""
