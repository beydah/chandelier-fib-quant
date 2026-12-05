# ----- HEADER --------------------------------------------------
# File: signal_queue.py
# Description: Thread-safe queue bridging scanner signals to GUI and headless consumers.

# ----- LIBRARY --------------------------------------------------

import queue as L_Que

# ----- VARIABLE --------------------------------------------------

Signal_Que = L_Que.Queue()
