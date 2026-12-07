FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# TTP caches its function table in a pickle inside its package and loads it on every run. Build
# it now, as root: at run time the unprivileged user cannot write it, so no template can plant
# code that the next request would load.
RUN python -c "from ttp import ttp; ttp(data='\ninterface x', template='\ninterface {{ i }}').parse(one=True)" \
    && test -f "$(python -c 'import os, ttp; print(os.path.dirname(ttp.__file__))')/ttp_dict_cache.pickle"

COPY app ./app

RUN useradd --system --no-create-home shim
USER shim

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8101

# No shell: the server must be the process that holds the token (it closes /proc to others).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8101"]
