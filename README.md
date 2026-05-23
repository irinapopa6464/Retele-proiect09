# Proiect 09 – Retea de noduri

## Rulare rapida

Deschide un terminal PowerShell in acest folder si ruleaza:

```
.\start_demo.ps1
```

Sau porneste manual 3 terminale, cate unul pentru fiecare nod:

```
python node.py config_node1.json
python node.py config_node2.json
python node.py config_node3.json
```

> Porneste intai Nod1, apoi Nod2, apoi Nod3 — fiecare se va conecta automat la primul nod disponibil din lista de proximitate.

---

## Comenzi disponibile

### Locale (executate pe nodul curent)
| Comanda | Descriere |
|---------|-----------|
| `ls` | Listeaza serviciile locale |
| `status <svc>` | Starea unui serviciu local |
| `start <svc>` | Porneste un serviciu local |
| `stop <svc>` | Opreste un serviciu local |

### La distanta (executate pe nodul conectat)
| Comanda | Descriere |
|---------|-----------|
| `rls` | Listeaza serviciile nodului conectat |
| `rstatus <svc>` | Starea unui serviciu la distanta |
| `rstart <svc>` | Porneste un serviciu la distanta |
| `rstop <svc>` | Opreste un serviciu la distanta |

### Meta
| Comanda | Descriere |
|---------|-----------|
| `info` | Afiseaza nodul la care esti conectat |
| `help` | Afiseaza ajutorul |
| `exit` | Iese din aplicatie |

---

## Scenarii de demonstratie

### 1. Listare servicii locale
```
Nod1> ls
  [ ] http_server              oprit
  [ ] notepad                  oprit
```

### 2. Pornire serviciu local
```
Nod1> start http_server
  [OK] 'http_server' pornit (PID 12345)
Nod1> status http_server
  http_server: pornit
```

### 3. Listare servicii la distanta (Nod1 vede serviciile lui Nod2)
```
Nod1> rls
  [ ] http_server              oprit
  [ ] wordpad                  oprit
```

### 4. Pornire serviciu la distanta
```
Nod1> rstart http_server
  [OK] 'http_server' pornit (PID 23456)
Nod1> rstatus http_server
  http_server: pornit
```

### 5. Oprire serviciu la distanta
```
Nod1> rstop http_server
  [OK] 'http_server' oprit
```

### 6. Starea conexiunii
```
Nod1> info
  Conectat la: localhost:5002
```

### 7. Reconectare automata
Inchide fereastra lui Nod2. In fereastra lui Nod1 vei vedea:
```
[Nod1] Conexiune pierduta cu localhost:5002
[Nod1] Conectat la localhost:5003
```
Nod1 se reconecteaza automat la urmatorul nod din lista de proximitate.

---

## Configurare noduri

Fiecare nod are un fisier JSON cu:

```json
{
  "name": "Nod1",
  "host": "localhost",
  "port": 5001,
  "proximity_list": [
    {"host": "localhost", "port": 5002},
    {"host": "localhost", "port": 5003}
  ],
  "services": [
    {
      "name": "http_server",
      "start": "python -m http.server 8081",
      "stop": ""
    }
  ]
}
```

- `port` — portul pe care nodul asculta conexiuni
- `proximity_list` — noduri la care incearca sa se conecteze (in ordine)
- `services` — serviciile gestionate de acest nod

---

## Arhitectura

Fiecare nod este simultan:
- **Server TCP** (asculta pe portul sau, accepta mai multi clienti simultan)
- **Client TCP** (mentine o singura conexiune catre un nod din lista de proximitate)

**Protocol**: JSON delimitat de newline (`\n`) pe TCP.

| Mesaj client → server | Raspuns server → client |
|----------------------|------------------------|
| `{"cmd": "list_services"}` | `{"type": "services_list", "services": [...]}` |
| `{"cmd": "status", "service": "X"}` | `{"type": "status_result", "service": "X", "status": "..."}` |
| `{"cmd": "start", "service": "X"}` | `{"type": "exec_result", "success": true, "message": "..."}` |
| `{"cmd": "stop", "service": "X"}` | `{"type": "exec_result", "success": true, "message": "..."}` |
