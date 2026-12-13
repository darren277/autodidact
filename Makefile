include .env

# Local development (uv): `make dev` runs the Flask dev server on $(PORT).
dev:
	uv run python wsgi.py

g:
	gunicorn sse:app --worker-class gevent --bind $(BIND_IP):$(BIND_PORT)

w:
	waitress-serve --listen=*:$(BIND_PORT) wsgi:app

w2:
	waitress-serve --host=127.0.0.1 --port=8000 --asyncore-loop-timeout=3600 --connection-limit=100 wsgi:app

create-db:
	uv run python manage.py create_database

create-tables:
	uv run python manage.py create_tables

# Schema migrations (see docs/SETUP.md). Usage: make db-migrate MSG="add quiz tables"
db-upgrade:
	uv run python manage.py upgrade_db

db-migrate:
	uv run flask --app main db migrate -m "$(MSG)"

seed-data:
	uv run python manage.py seed_data

drop:
	uv run python manage.py drop

# Usage: make import-openproject PROJECT=learning [OWNER=you@example.com] [ARGS=--dry-run]
import-openproject:
	uv run python manage.py import_openproject $(PROJECT) $(if $(OWNER),--owner $(OWNER)) $(ARGS)



# Docker
auth:
	aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin $(DOCKER_REGISTRY)

create-repo:
	aws ecr create-repository --repository-name $(FLASK_IMAGE) --region us-east-1 || true

docker-flask:
	docker build --build-arg PORT=$(FLASK_PORT) -t $(DOCKER_REGISTRY)/$(FLASK_IMAGE):$(IMAGE_TAG) -f Dockerfile .
	docker push $(DOCKER_REGISTRY)/$(FLASK_IMAGE):$(IMAGE_TAG)


# Kubernetes and Helm
k8s-init:
	kubectl create namespace $(NAMESPACE)

k8s-auth:
	kubectl create secret docker-registry ecr-secret --docker-server=$(DOCKER_REGISTRY) --docker-username=AWS --docker-password=$(DOCKER_PASSWORD) --namespace=$(NAMESPACE)

SECRETS=--set postgres.secret.user="$(POSTGRES_USER)" --set postgres.secret.pass="$(POSTGRES_PASS)" --set auth.google.clientId="$(GOOGLE_CLIENT_ID)" --set auth.google.secret.clientSecret="$(GOOGLE_CLIENT_SECRET)" --set openai-secret-api-key.apiKey="$(OPENAI_API_KEY)" --set flask-secret.flaskAppSecret="$(FLASK_APP_SECRET)"

k8s-deploy:
	kubectl create namespace $(NAMESPACE) || true
	helm upgrade --install $(NAMESPACE) ./k8s --namespace $(NAMESPACE) $(SECRETS) -f ./k8s/values.yaml


k8s-debug:
	kubectl create namespace $(NAMESPACE) --dry-run=client -o yaml | kubectl apply -f -
	helm template $(NAMESPACE) ./k8s -f ./k8s/values.yaml | kubectl apply --namespace $(NAMESPACE) -f - --dry-run=server
