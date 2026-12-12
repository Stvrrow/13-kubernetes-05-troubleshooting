# Домашнее задание к занятию Troubleshooting - Стрельников Александр

### Цель задания

Устранить неисправности при деплое приложения.

---

### Задание. При деплое приложение web-consumer не может подключиться к auth-db. Необходимо это исправить

1. Установить приложение по команде:
```shell
kubectl apply -f https://raw.githubusercontent.com/netology-code/kuber-homeworks/main/3.5/files/task.yaml
```
2. Выявить проблему и описать.
3. Исправить проблему, описать, что сделано.
4. Продемонстрировать, что проблема решена.


**Решение:**

**Развёртывание и воспроизведение ошибки**

Использовал кластер Kubernetes `v1.34.13`, установленный в задании 3.2. Создал namespace `web` и `data` из [namespaces.yaml](manifests/namespaces.yaml): исходный манифест ссылался на них, но не содержал объектов Namespace.

Применил приложение по команде из условия. Сохранил неизменённый [исходный манифест](manifests/task-original.yaml). Получил две реплики `web-consumer` в `web`, одну реплику `auth-db` и Service `auth-db` в `data`.

Проверил состояние ресурсов и логи клиента:

```bash
kubectl -n web get deployments,pods -o wide
kubectl -n data get deployments,pods,services -o wide
kubectl -n web logs -l app=web-consumer --tail=3 --prefix=true
```

Pod находились в состоянии `Running`, однако обе реплики клиента каждые пять секунд выводили ошибку:

```text
curl: (6) Couldn't resolve host 'auth-db'
```

![Исходное состояние приложения и ошибка DNS в обеих репликах](img/01-before.png)

**Диагностика причины**

Проверил Service, EndpointSlice и настройки DNS внутри клиента:

```bash
kubectl -n data get endpointslices -l kubernetes.io/service-name=auth-db
kubectl -n web get service
kubectl -n web exec deployment/web-consumer -- cat /etc/resolv.conf
```

Service `auth-db` имел ClusterIP `10.110.66.42` и направлял запросы на TCP/80 Pod `10.244.1.3`. В namespace `web` Service отсутствовали. В `/etc/resolv.conf` клиента находился список поиска:

```text
search web.svc.cluster.local svc.cluster.local cluster.local
nameserver 10.96.0.10
options ndots:5
```

В исходной команде `curl auth-db` использовалось короткое имя сервиса. Клиент искал его в своём namespace `web`, тогда как нужный Service находился в `data`. Имя сервиса не разрешалось; соединение с сервером ещё не устанавливалось.

Из одного и того же контейнера сравнил два обращения:

```bash
kubectl -n web exec deployment/web-consumer -- curl -sSI --connect-timeout 3 --max-time 10 http://auth-db/
kubectl -n web exec deployment/web-consumer -- curl -sSI --connect-timeout 3 --max-time 10 http://auth-db.data.svc.cluster.local/
```

Первый запрос завершился с кодом **6** и ошибкой разрешения имени. Второй вернул **HTTP/1.1 200 OK** от `nginx/1.19.1`. Это подтвердило исправность сервера, Service и сети: причиной было обращение к сервису другого namespace по короткому имени.

![Проверка EndpointSlice, DNS search и HTTP по полному имени](img/02-diagnosis.png)

**Исправление**

В [исправленном манифесте](manifests/task-fixed.yaml) заменил только имя сервиса в команде `web-consumer`:

```diff
-        - while true; do curl auth-db; sleep 5; done
+        - while true; do curl auth-db.data.svc.cluster.local; sleep 5; done
```

Применил изменение и дождался rolling update:

```bash
kubectl apply -f manifests/task-fixed.yaml
kubectl -n web rollout status deployment/web-consumer --timeout=120s
kubectl -n web rollout history deployment/web-consumer
```

Обновился только Deployment `web-consumer`, в истории появилась ревизия **2**. Deployment `auth-db` и его Service остались `unchanged`. Сохранил два экземпляра клиента и исходные образы. После обновления дождался завершения старых Pod.

![Минимальное изменение команды клиента и завершённое обновление](img/03-fix.png)

**Проверка результата**

Проверил обе новые реплики отдельно: выполнил curl к `http://auth-db.data.svc.cluster.local/` из каждого Pod. Оба запроса завершились без ошибок и вернули **HTTP 200**.

В логах обоих клиентов появилась страница **Welcome to nginx!**. В access log `auth-db` зафиксированы ответы `200` на запросы от IP новых клиентов: `10.244.5.4` и `10.244.3.4`.

```bash
kubectl -n web get deployments,pods -o wide
kubectl -n web logs -l app=web-consumer --tail=60 --prefix=true | grep -F 'Welcome to nginx!'
kubectl -n data logs deployment/auth-db --tail=6
```

Deployment `web-consumer` имел **2/2** готовых реплики. Периодические запросы из исправленной команды успешно достигали `auth-db`.

![HTTP 200 из обеих реплик и успешные запросы в логах сервера](img/04-after.png)
