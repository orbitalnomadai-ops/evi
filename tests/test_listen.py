

def test_loudest_dbfs_finds_the_loud_part():
    import numpy as np
    from voice.listen import FRAME, loudest_dbfs
    quiet = np.zeros(FRAME * 5, dtype=np.int16)
    loud = np.full(FRAME, 3277, dtype=np.int16)                 # one tenth of full scale: -20 dBFS
    assert abs(loudest_dbfs(np.concatenate([quiet, loud, quiet])) - (-20.0)) < 0.1
    assert loudest_dbfs(np.zeros(0, dtype=np.int16)) < -150      # empty recording: silence
