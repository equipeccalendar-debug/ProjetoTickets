from flask import Flask, render_template_string, request, jsonify
import requests
from datetime import datetime, timedelta
import json
import os
import re

app = Flask(__name__)

# === CONFIGURAÇÕES GERAIS ===
BASE_URL_TICKETS = "https://secullum.api002.octadesk.services/tickets"
BASE_URL_CHAT    = "https://secullum.api002.octadesk.services/chat"

SUBDOMAIN = "secullum"
USERNAME = "filipe.baldi@secullum.com.br"
APITOKEN = "31982bd2-f692-4691-8d55-0a67d16906d3.7e691611-9709-4fd1-9283-dc19fb3d5984"

ID_CHANNEL_CHAT = "c3ba6bb5-df99-4e32-8112-9eb5d0dd89a0" 

# Grupos de TICKETS (Filtro Visual)
TICKET_GROUPS = [
    "2bc059cc-8714-4dcb-83ee-5130999db195", # Suporte
    "a8460d27-63ce-48f4-a275-e166cf716c1c"  # Suporte Especialista
]

# Grupos de CHATS (Denominador/Contagem)
CHAT_GROUPS = [
    "640a0880a066ef001ca2d96c", # Suporte Acesso
    "5d8a67187ef5d0001ae18bff", # Suporte
    "68234e698dfa8b75fe59c253"  # Suporte Especialista
]

STATUS = "Todos"

# === FUNÇÕES AUXILIARES ===

def build_headers():
    return {
        "accept": "application/json",
        "subdomain": SUBDOMAIN,
        "username": USERNAME,
        "x-api-key": APITOKEN
    }

def normalize_ticket_data(t: dict) -> dict:
    if not isinstance(t, dict): return t
    
    def get_name(obj, key):
        val = obj.get(key)
        if isinstance(val, dict): return val.get('name')
        return val

    custom_fields = t.get('customField', {})
    id_case = custom_fields.get('id_case') if isinstance(custom_fields, dict) else None
    
    # Datas
    created_at = t.get('createdAt')
    resolution_date = t.get('resolutionDate')

    # Calcula segundos
    resolution_seconds = 0
    if created_at and resolution_date:
        try:
            start = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
            end = datetime.fromisoformat(resolution_date.replace('Z', '+00:00'))
            if end > start:
                resolution_seconds = (end - start).total_seconds()
        except: pass

    return {
        'number': t.get('number'),
        'summary': t.get('summary') or t.get('descriptionAsText'),
        'link': f"https://app.octadesk.com/ticket/edit/{t.get('number')}",
        'status': get_name(t, 'status') or t.get('currentStatusName'),
        'type': get_name(t, 'type') or t.get('form', {}).get('name') or '-',
        'channel': get_name(t, 'channel') or '-',
        'group': get_name(t, 'group') or '-',
        'createdAt': created_at,
        'resolutionDate': resolution_date,
        'resolutionSeconds': resolution_seconds, 
        'id_case': id_case or '-' 
    }

# === FILTROS (Restaurada lógica de Data Específica) ===

def build_ticket_filters(status, tipo_data, data_especifica, data_inicio, data_fim, modo_pesquisa):
    filters = []
    api_date_field = "createdAt" if tipo_data == "criado" else "doneDate"
    
    # 1. Modo
    if modo_pesquisa == "ligacoes":
        filters.append({"property": "form.name", "operator": "eq", "value": "Registro Ligações"})
    elif modo_pesquisa == "chats":
        filters.append({"property": "channel.id", "operator": "eq", "value": ID_CHANNEL_CHAT})

    # 2. Status
    if status and status != "Todos":
        filters.append({"property": "status.name", "operator": "eq", "value": status})
    
    # 3. Datas (Lógica Dupla)
    if data_especifica:
        # Lógica exata de 24h
        data_base = datetime.strptime(data_especifica, "%Y-%m-%d").date()
        next_day = (data_base + timedelta(days=1)).strftime("%Y-%m-%d")
        filters.append({"property": api_date_field, "operator": "ge", "value": data_especifica})
        filters.append({"property": api_date_field, "operator": "lt", "value": next_day})
    else:
        # Lógica de Intervalo
        filters.append({"property": api_date_field, "operator": "ge", "value": data_inicio})
        filters.append({"property": api_date_field, "operator": "le", "value": data_fim})
    
    params = {}
    for i, f in enumerate(filters):
        params[f"filters[{i}][property]"] = f["property"]
        params[f"filters[{i}][operator]"] = f["operator"]
        params[f"filters[{i}][value]"] = f["value"]
    
    params["page"] = 1
    params["limit"] = 100
    params["sort[direction]"] = "asc"
    return params

def fetch_tickets_paginated(headers, params):
    all_tickets = []
    page = 1
    
    while True:
        params["page"] = page
        try:
            response = requests.get(BASE_URL_TICKETS, headers=headers, params=params, timeout=20)
            if response.status_code != 200: break
            
            data = response.json()
            items = data.get('data') if isinstance(data, dict) else data
            if not isinstance(items, list): items = []

            if not items: break
            all_tickets.extend(items)
            if len(items) < 100: break
            page += 1
        except: break
    return all_tickets

def fetch_chat_count(headers, data_especifica, data_inicio, data_fim):
    total = 0
    date_filters = []

    # Configura filtros de data para Chat
    if data_especifica:
        data_base = datetime.strptime(data_especifica, "%Y-%m-%d").date()
        next_day = (data_base + timedelta(days=1)).strftime("%Y-%m-%d")
        date_filters.append({"property": "createdAt", "operator": "ge", "value": data_especifica})
        date_filters.append({"property": "createdAt", "operator": "lt", "value": next_day})
    else:
        date_filters.append({"property": "createdAt", "operator": "ge", "value": data_inicio})
        date_filters.append({"property": "createdAt", "operator": "le", "value": data_fim})

    for group_id in CHAT_GROUPS:
        page = 1
        while True:
            params = {}
            idx = 0
            for df in date_filters:
                params[f"filters[{idx}][property]"] = df["property"]
                params[f"filters[{idx}][operator]"] = df["operator"]
                params[f"filters[{idx}][value]"] = df["value"]
                idx += 1
            
            params[f"filters[{idx}][property]"] = "group.id"
            params[f"filters[{idx}][operator]"] = "eq"
            params[f"filters[{idx}][value]"] = group_id
            
            params["page"] = page
            params["limit"] = 100
            
            try:
                response = requests.get(BASE_URL_CHAT, headers=headers, params=params, timeout=20)
                if response.status_code != 200: break
                
                data = response.json()
                items = data.get('data') if isinstance(data, dict) else data
                if not isinstance(items, list): items = []
                
                count = len(items)
                total += count
                if count < 100: break
                page += 1
            except: break
    return total

# === ROTAS ===

@app.route("/", methods=["GET"])
def index():
    project_root = os.path.abspath(os.path.dirname(__file__))
    index_path = os.path.join(project_root, "index.html")
    try:
        with open(index_path, "r", encoding="utf-8") as f:
            return render_template_string(f.read())
    except:
        return "<h1>Erro: index.html não encontrado.</h1>"

@app.route("/api/search_chunk", methods=["POST"])
def search_chunk():
    """API que processa um pequeno intervalo de tempo OU uma data específica"""
    req_data = request.json
    
    data_especifica = req_data.get('data_especifica') # Novo
    data_inicio = req_data.get('data_inicio')
    data_fim = req_data.get('data_fim')
    tipo_data = req_data.get('tipo_data')
    status = req_data.get('status')
    modo_pesquisa = req_data.get('modo_pesquisa')
    
    headers = build_headers()
    
    # 1. Buscar Tickets (Passando data_especifica também)
    params = build_ticket_filters(status, tipo_data, data_especifica, data_inicio, data_fim, modo_pesquisa)
    raw_tickets = fetch_tickets_paginated(headers, params)
    
    # 2. Filtrar Grupos
    filtered_tickets = []
    for t in raw_tickets:
        gid = t.get('group', {}).get('id')
        if gid in TICKET_GROUPS:
            filtered_tickets.append(normalize_ticket_data(t))
            
    # 3. Contar Chats
    chat_count = 0
    if modo_pesquisa == "chats":
        chat_count = fetch_chat_count(headers, data_especifica, data_inicio, data_fim)
        
    return jsonify({
        "tickets": filtered_tickets,
        "chat_base_count": chat_count
    })

if __name__ == "__main__":
    app.run(debug=True, host='0.0.0.0', port=5001)