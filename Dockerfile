FROM searxng/searxng

RUN /usr/local/searxng/.venv/bin/python -m ensurepip
RUN /usr/local/searxng/.venv/bin/python -m pip install pymongo
COPY searx/engines/mongodb.py /usr/local/searxng/searx/engines/
COPY searx/engines/gmx.py /usr/local/searxng/searx/engines/
COPY searx/webapp.py /usr/local/searxng/searx/
COPY searx/engines/wolframalpha_noapi.py /usr/local/searxng/searx/engines/
COPY searx/search/processors/abstract.py /usr/local/searxng/searx/search/processors/
RUN /usr/local/searxng/.venv/bin/python -m compileall -q -f /usr/local/searxng/searx/engines/mongodb.py
RUN /usr/local/searxng/.venv/bin/python -m compileall -q -f /usr/local/searxng/searx/engines/gmx.py
RUN /usr/local/searxng/.venv/bin/python -m compileall -q -f /usr/local/searxng/searx/webapp.py
RUN /usr/local/searxng/.venv/bin/python -m compileall -q -f /usr/local/searxng/searx/engines/wolframalpha_noapi.py
RUN /usr/local/searxng/.venv/bin/python -m compileall -q -f /usr/local/searxng/searx/search/processors/abstract.py
