__version__ = '5.3.1'

# requests looks for a character-set guesser when it is imported, and the one it
# finds brings in every text encoding Python has (96 modules, its tables with
# them) for something asked only of an answer that does not say what it is in.
# Without one, such an answer is read as UTF-8.
import sys as _sys  # noqa: E402
import warnings as _warnings  # noqa: E402

_sys.modules.setdefault('charset_normalizer', None)
_sys.modules.setdefault('chardet', None)
_warnings.filterwarnings('ignore', message='.*character detection dependency.*')
