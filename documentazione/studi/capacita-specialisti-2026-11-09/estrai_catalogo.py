"""Read code schemas and temporary OpenAPI apps; export no user data and perform no inference."""
import ast
import csv
import hashlib
import importlib
import inspect
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel

from raglab.api import create_app
from raglab.graph_studio import node_catalog
from raglab.platform import create_app as platform_app

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
MODULES = [
    'models','pdf_models','embeddings','generation','accounts','pipeline_models','agent_models',
    'knowledge.models','knowledge.agent','knowledge.api','advisor.models','advisor.api',
    'api','import_api','memory_api','datasets','experiments','agent_tools','endpoint_tools',
    'decisions','platform','technical_export','graphs',
]
CONFIGS = {
    'ChunkConfig':'chunking', 'RetrievalConfig':'classic_rag', 'ParseConfig':'documents',
    'ParsingDefaults':'documents', 'EmbeddingConfig':'models', 'LLMConfig':'models',
    'UserSettings':'models','MultiQueryConfig':'query','HyDEConfig':'query','MMRConfig':'context',
    'RerankConfig':'context','GenerateConfig':'prompt','MemoryConfig':'memory','RewriteConfig':'query',
    'IndexRefConfig':'chunking','AgentConfig':'architecture','LoopConfig':'architecture',
    'RouterConfig':'architecture','ComplexityConfig':'architecture','DecisionConfig':'architecture',
    'ToolsConfig':'tools','MCPToolsConfig':'tools','MergeConfig':'context','BuildConfig':'graph_rag',
    'GraphRetrievalConfig':'graph_rag','GraphAgentConfig':'graph_rag',
}
REQUESTS = {
    'AdvisorRequest':'coordinator','ChunkingRequest':'chunking','QueryRequest':'architecture',
    'GraphRequest':'architecture','SaveGraphRequest':'assembler','ParseRequest':'documents',
    'IndexRequest':'chunking','ReparseRequest':'documents','BuildRequest':'graph_rag',
    'VectorRequest':'graph_rag','CreateConversation':'memory','UpdateConversation':'memory',
    'DatasetRequest':'evaluation','ImportRequest':'evaluation','Item':'evaluation','Evidence':'evaluation',
    'Axis':'evaluation','SearchRequest':'evaluation','Connection':'tools','DecisionConnection':'tools',
    'EndpointTool':'tools','ToolTest':'tools','Login':'system','SaveSettings':'system',
    'ResumeRequest':'coordinator','BuildDraft':'assembler','Graph':'assembler','ExportRequest':'assembler',
}
EXPLICIT = {
    'ChunkConfig':('frontend/src/ChunkingPanel.tsx','frontend/src/SetupPanel.tsx'),
    'ParseConfig':('frontend/src/ParsingFields.tsx',),
    'ParsingDefaults':('frontend/src/ParsingDefaultsPanel.tsx','frontend/src/SetupPanel.tsx'),
    'EmbeddingConfig':('frontend/src/SetupPanel.tsx',),
    'UserSettings':('frontend/src/SetupPanel.tsx',),
    'MultiQueryConfig':('frontend/src/GraphStudio.tsx',),'HyDEConfig':('frontend/src/GraphStudio.tsx',),
    'MMRConfig':('frontend/src/GraphStudio.tsx',),'RerankConfig':('frontend/src/GraphStudio.tsx',),
    'GenerateConfig':('frontend/src/GraphStudio.tsx',),'RetrievalConfig':('frontend/src/GraphStudio.tsx',),
    'MemoryConfig':('frontend/src/MemoryFields.tsx',),'RewriteConfig':('frontend/src/MemoryFields.tsx',),
    'AgentConfig':('frontend/src/AgentFields.tsx',),'LoopConfig':('frontend/src/AgentFields.tsx',),
    'RouterConfig':('frontend/src/DecisionFields.tsx',),'ComplexityConfig':('frontend/src/DecisionFields.tsx',),
    'DecisionConfig':('frontend/src/DecisionFields.tsx',),
    'ToolsConfig':('frontend/src/AgentFields.tsx',),'MCPToolsConfig':('frontend/src/AgentFields.tsx',),
    'Connection':('frontend/src/MCPConnections.tsx',),'DecisionConnection':('frontend/src/DecisionFields.tsx',),
    'EndpointTool':('frontend/src/EndpointTools.tsx',),'ToolTest':('frontend/src/EndpointTools.tsx',),
    'BuildConfig':('frontend/src/GraphRagPanel.tsx',),'GraphRetrievalConfig':('frontend/src/KnowledgeFields.tsx',),
    'GraphAgentConfig':('frontend/src/GraphAgentFields.tsx',),'MergeConfig':('frontend/src/GraphStudio.tsx',),
    'IndexRefConfig':('frontend/src/GraphStudio.tsx',),'AdvisorRequest':('frontend/src/AdvisorPanel.tsx',),
    'SearchRequest':('frontend/src/ExperimentPanel.tsx',),'Axis':('frontend/src/ExperimentPanel.tsx',),
    'Item':('frontend/src/DatasetEditor.tsx',),'DatasetRequest':('frontend/src/GoldenDatasetPanel.tsx',),
    'ImportRequest':('frontend/src/GoldenDatasetPanel.tsx',),'SaveSettings':('frontend/src/SetupPanel.tsx',),
    'Login':('frontend/src/AccountGate.tsx',),
}
API_ONLY = {
    'ChunkConfig':{'tokenizer_revision'},
    'EmbeddingConfig':{'max_image_bytes','cache_revision','max_input_bytes','max_batch_bytes','batch_size',
        'max_index_calls','max_index_token_estimate','price_per_million_snapshot','price_date'},
    'UserSettings':{'timeout'},'RouterConfig':{'max_output_tokens'},
    'ComplexityConfig':{'max_output_tokens'},'DecisionConfig':{'max_output_tokens'},
    'AdvisorRequest':{'discussion_rounds','max_tool_calls'},
    'Item':{'id','language','category','evidence_sets'},
}
SECRET_NAMES = {'password','api_key','token','client_secret'}
READONLY = {'price_per_million_snapshot','price_date','schema_version'}


def dump(name, value):
    (ROOT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def field_source(model, field):
    for base in model.__mro__:
        try:
            path = Path(inspect.getsourcefile(base))
            tree=ast.parse(path.read_text())
        except (TypeError,OSError):
            continue
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name==base.__name__:
                for n in node.body:
                    if isinstance(n,ast.AnnAssign) and isinstance(n.target,ast.Name) and n.target.id==field:
                        return {'file':str(path.relative_to(REPO)), 'line':n.lineno}
    return {}


def owner_for(name, field, fallback):
    if field in SECRET_NAMES:return 'system'
    if name in {'Graph','Node','Edge'}:return 'assembler'
    if name=='UserSettings' and field=='embedding':return 'models'
    if name=='UserSettings' and field=='parsing':return 'documents'
    if name in {'AgentConfig','LoopConfig','RouterConfig','ComplexityConfig','DecisionConfig'}:
        if field in {'prompt','model','reviewer_model','review_prompt','easy_model','hard_model','max_output_tokens','require_sources','citation_policy'}:return 'prompt'
        if field=='memory':return 'memory'
        if field in {'connection_id','max_tool_calls'}:return 'tools'
        if field=='context_tokens':return 'context'
        if field=='top_k':return 'classic_rag'
    if name=='IndexRequest' and field=='collection_mode':return 'documents'
    if name=='RewriteConfig' and field=='memory':return 'memory'
    if name in {'RetrievalConfig','GraphRetrievalConfig'} and field=='context_tokens':return 'context'
    if name=='QueryRequest':
        if field in {'top_k','mode','candidate_k','rrf_k','min_score','max_per_document','section_contains','document_name'}:return 'classic_rag'
        if field=='context_tokens':return 'context'
        if field=='rewrite':return 'query'
        if field in {'conversation_id','conversation_revision'}:return 'memory'
        if field=='benchmark_id':return 'evaluation'
        if field=='question':return 'analyst'
        if field in {'max_api_calls','max_estimated_tokens'}:return 'coordinator'
    if name=='AdvisorRequest':
        if field in {'goal','constraints'}:return 'analyst'
        if field=='models':return 'prompt'
        if field in {'objective','max_dev_questions','dataset_id','evaluate','minimum_improvement','latency_limit_ms','query_cost_limit_usd'}:return 'evaluation'
        if field in {'graph','mode'}:return 'architecture'
    return fallback


def surface(name, field):
    if field in SECRET_NAMES:return 'user_secret_only'
    if field in API_ONLY.get(name,set()):return 'api_or_graph_json_no_dedicated_control'
    if name in EXPLICIT:return 'dedicated_or_conditional_ui'
    return 'request_or_api; see request map'


def resolve(schema, root):
    while '$ref' in schema:
        ref=schema['$ref'];schema=root
        for part in ref.removeprefix('#/').split('/'):schema=schema[part]
    return schema


def expand(schema, root, path, owner, rows, source, family, inherited_owner=None, seen=()):
    schema=resolve(schema,root)
    branches=schema.get('anyOf',schema.get('oneOf',[]))
    if branches:
        nonnull=[s for s in branches if s.get('type')!='null']
        if len(nonnull)==1:
            expand(nonnull[0],root,path,owner,rows,source,family,inherited_owner,seen)
            return
    if 'properties' in schema:
        title=schema.get('title','')
        if title in seen:return
        for key,value in schema['properties'].items():
            primary=owner_for(title or family,key,owner)
            full=path+'.'+key if path else key
            child=resolve(value,root)
            row={'family':family,'path':full,'owner':primary,'schema':value,'required':key in schema.get('required',[]),
                 'source':source,'ui':surface(title or family,key),'nested_schema':title or family,
                 'authority':'user_secret_only' if key in SECRET_NAMES else 'user_intent_reference_not_rewritten' if key in {'goal','constraints','question'} and (title or family) in {'AdvisorRequest','QueryRequest'} else 'metadata_not_an_optimization_knob' if key in READONLY else 'recommend_configuration_within_policy'}
            rows.append(row)
            expand(child,root,full,primary,rows,source,family,primary,seen+(title,))
    elif schema.get('type')=='array' and isinstance(schema.get('items'),dict):
        item=resolve(schema['items'],root)
        if 'properties'in item:expand(item,root,path+'[]',owner,rows,source,family,owner,seen)


def main():
    models={}
    for suffix in MODULES:
        module=importlib.import_module('raglab.'+suffix)
        for name,model in inspect.getmembers(module,inspect.isclass):
            if model.__module__==module.__name__ and issubclass(model,BaseModel):
                models[module.__name__+'.'+name]=model
    schemas={name:model.model_json_schema()for name,model in models.items()}
    dump('schemi-modelli.json',schemas)
    nodes=node_catalog();dump('catalogo-nodi.json',nodes)
    with TemporaryDirectory(prefix='ai-studio-openapi-study-') as directory:
        app=create_app(Path(directory)/'lab')
        platform=platform_app(Path(directory)/'accounts')
        api=app.openapi();account=platform.openapi()
        dump('openapi-app.json',api);dump('openapi-account.json',account)
    rows=[];families=[]
    for qualified,model in sorted(models.items()):
        name=model.__name__
        if name not in CONFIGS and name not in REQUESTS:continue
        # Evidence/Connection class-name collisions: knowledge Evidence is output only.
        if qualified=='raglab.knowledge.models.Evidence':continue
        owner=CONFIGS.get(name,REQUESTS.get(name))
        if qualified=='raglab.advisor.api.BuildRequest':owner='assembler'
        schema=schemas[qualified]
        start=len(rows)
        expand(schema,schema,'',owner,rows,{},name)
        for row in rows[start:]:
            field=row['path'].split('.')[0].split('[')[0]
            row['source']=field_source(model,field)
            row['qualified_model']=qualified
        families.append({'id':qualified,'name':name,'kind':'configuration' if name in CONFIGS else 'request_or_input',
            'owner':owner,'direct_fields':len(model.model_fields),'expanded_paths':len(rows)-start,
            'ui_files':list(EXPLICIT.get(name,())), 'source_file':str(Path(inspect.getsourcefile(model)).relative_to(REPO)),
            'source_line':inspect.getsourcelines(model)[1]})
    dump('famiglie.json',families);dump('parametri.json',rows)
    requests=[]
    for scope,spec in [('app',api),('account',account)]:
        for route,methods in spec['paths'].items():
            for method,operation in methods.items():
                if method not in {'get','post','put','patch','delete'}:continue
                requests.append({'scope':scope,'method':method.upper(),'path':route,
                    'parameters':operation.get('parameters',[]),'request_body':operation.get('requestBody'),
                    'operation_id':operation.get('operationId')})
    dump('mappa-api.json',requests)
    api_rows=[]
    for operation in requests:
        route=operation['path']
        primary=('system' if operation['scope']=='account' or '/oauth/' in route else
            'tools' if '/mcp/' in route or '/tools/' in route or '/decisions/' in route else
            'graph_rag' if '/knowledge' in route else
            'evaluation' if '/experiments' in route or '/datasets' in route or '/judge' in route else
            'coordinator' if '/advisor/' in route or '/executions/' in route else
            'memory' if '/conversations' in route else
            'documents' if '/imports' in route or '/documents' in route or '/assets/' in route else
            'assembler')
        for param in operation['parameters']:
            api_rows.append({'operation':operation['method']+' '+route,'name':param['name'],
                'location':param['in'],'owner':primary,'schema':param.get('schema',{}),
                'authority':'user_authentication_flow_only' if '/oauth/' in route else 'resource_selector_or_bounded_operation'})
        for media,body in (operation.get('request_body') or {}).get('content',{}).items():
            schema=body['schema']
            if schema.get('$ref','').split('/')[-1].startswith('Body_'):
                component=api['components']['schemas'][schema['$ref'].split('/')[-1]]
                for key,value in component.get('properties',{}).items():
                    api_rows.append({'operation':operation['method']+' '+route,'name':key,'location':'multipart',
                        'owner':primary,'schema':value,'authority':'selected_corpus_only'})
            elif '$ref'not in schema:
                api_rows.append({'operation':operation['method']+' '+route,'name':'body.index_id' if route=='/api/datasets/pilot' else 'body.*','location':media,
                    'owner':primary,'schema':schema,'authority':'open_schema; inspect endpoint logic'})
    dump('parametri-operazioni-api.json',api_rows)

    files=[*REPO.joinpath('src/raglab').rglob('*.py'),*REPO.joinpath('frontend/src').glob('*.tsx'),*REPO.joinpath('frontend/src').glob('*.ts')]
    dump('manifest.json',{'date':'2026-11-09','scope':'Source audit; schemas and temporary OpenAPI apps; no models/tools executed',
        'families':len(families),'configuration_families':sum(f['kind']=='configuration' for f in families),
        'direct_schema_fields':sum(f['direct_fields']for f in families),'expanded_parameter_paths':len(rows),
        'query_node_types':len(nodes),'api_routes':len(requests),'api_operation_parameters':len(api_rows),'all_model_schemas':len(schemas),'new_model_calls':0,
        'source_sha256':{str(p.relative_to(REPO)):hashlib.sha256(p.read_bytes()).hexdigest()for p in sorted(files)},
        'limitations':['Expanded paths repeat shared models in different request contexts. Not a count of independent algorithms.',
            'UI classifications are family-aware source evidence, not browser automation; conditional visibility differs.',
            'Secret field names and schemas only; no real keys/settings/database/configuration read.',
            'Dynamic metadata keys and external tool schemas are open sets, not finite exhaustive value lists.']})
    with (ROOT/'parametri.csv').open('w',newline='')as file:
        writer=csv.DictWriter(file,fieldnames=['family','path','owner','ui','authority','required','type','default','enum','limits','source'])
        writer.writeheader()
        for row in rows:
            field=row['schema']
            writer.writerow({**{k:row[k]for k in ['family','path','owner','ui','authority','required']},
                'type':field.get('type',field.get('$ref',field.get('anyOf',''))),
                'default':json.dumps(field.get('default'),ensure_ascii=False) if 'default'in field else '',
                'enum':json.dumps(field.get('enum',[]),ensure_ascii=False),
                'limits':json.dumps({k:v for k,v in field.items()if k in ['minimum','maximum','exclusiveMinimum','exclusiveMaximum','minLength','maxLength','pattern','minItems','maxItems']},ensure_ascii=False),
                'source':str(row['source'].get('file',''))+':'+str(row['source'].get('line',''))})
    print(json.dumps({'families':len(families),'expanded_paths':len(rows),'nodes':len(nodes),'routes':len(requests),'new_model_calls':0}))


if __name__=='__main__':main()
