# Repo Builder itself. The normal way is to run it on your own computer (see README.md),
# because it builds other projects with your Docker.
#
# A container only reaches Docker if you mount the host's Docker socket, which gives it
# control of Docker on your computer. Publish the port to 127.0.0.1 only:
#
#   docker build -t repo-builder .
#   docker run -p 127.0.0.1:8000:8000 -v /var/run/docker.sock:/var/run/docker.sock repo-builder
#
# Limit: Run fails from inside the container, because runner.py waits for the project at
# 127.0.0.1, which here is the container and not your computer.

FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

# The Docker command and its build plugin only, not the daemon.
COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker:cli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/local/libexec/docker/cli-plugins/docker-buildx

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# 0.0.0.0 is inside the container. What reaches it is set by -p when you run it.
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
