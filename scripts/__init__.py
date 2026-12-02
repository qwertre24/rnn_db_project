"""scripts 包：显式声明为常规包。

为什么不省略这个文件：项目根目录下的 `scripts/` 若只是命名空间包（PEP 420），
会被 site-packages 里同名的 `scripts` 包（Anaconda 自带）抢占，
导致 `python -m scripts.test_api` 报 No module named 'scripts.test_api'。
补上 __init__.py 后，当前目录（sys.path[0]）里的常规包优先级更高。
"""
