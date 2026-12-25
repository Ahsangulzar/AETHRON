"""A stand-in for an OpenAI-compatible provider."""
import json,re,sys,time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s): b=json.dumps({"data":[{"id":"mock-large"}]}).encode(); s.send_response(200); s.end_headers(); s.wfile.write(b)
    def do_POST(s):
        q=json.loads(s.rfile.read(int(s.headers['content-length']))); m=q['messages']; sysm=m[0]['content'] if m[0]['role']=='system' else ''; last=m[-1]; lu=[x for x in m if x['role']=='user'][-1]['content']; tools=[t['function']['name'] for t in q.get('tools',[])]
        if q['model']=='limited': s.send_response(429); s.send_header('retry-after','5'); s.end_headers(); s.wfile.write(b'{"error":{"message":"slow"}}'); return
        if q['model']=='notools' and 'tools' in q: s.send_response(400); s.end_headers(); s.wfile.write(b'{"error":{"message":"tools not supported"}}'); return
        calls=[]; text=''
        def call(n,**a): calls.append({"index":len(calls),"id":f"c{len(calls)}{time.time_ns()}","type":"function","function":{"name":n,"arguments":json.dumps(a)}})
        done=last['role']=='tool' or str(last.get('content','')).startswith('[Result')
        slow=0.012
        if 'You plan work' in sysm:
            text=json.dumps({"title":"Laptop recommendation under 150,000 rupees","steps":[{"id":1,"agent":"atlas","title":"Find current models and prices","task":"research","needs":[]},{"id":2,"agent":"vector","title":"Score battery, speed and value","task":"analyse","needs":[]},{"id":3,"agent":"quill","title":"Write the one-page recommendation","task":"write","needs":[1,2]}]}); slow=.02
        elif 'what the user must hold in their hands' in sysm: text=json.dumps({"result":"The answer","must":["It answers the task"]})
        elif 'POINTS TO CHECK' in str(lu): text='{"done": true, "missing": ""}'
        elif 'live voice meeting' in sysm:
            n=re.search(r'You are (\w+)',sysm).group(1); text={"Atlas":"The three weeks are tight but realistic. Most learners decide in the last five days, so the first ten should build trust, not sell.","Forge":"I can have the registration page and the WhatsApp reply flow ready by day four. That removes the slowest step.","Quill":"Then the message is simple: one skill, four months, no fee. I will write it in Urdu and English.","Muse":"Open with a student's real first income, not a course list. That is the picture people share."}.get(n,"I agree, and I will prepare my part."); time.sleep(.5)
        elif 'Which pieces of work' in str(lu): text='[{"agent":"forge","task":"Build the registration page"}]'
        elif 'Which two or three should answer' in str(lu): text='["quill","muse"]'
        elif done:
            r=last['content']; text='FAILED was reported: '+r if 'FAILED' in r else 'Here is what I found.\n\n**Result:** '+r[:160].replace('\n',' ')
        elif 'ask team' in lu and 'delegate' in tools: call('delegate',tasks=[{"agent":"Atlas","task":"say facts"},{"agent":"Vector","task":"say numbers"},{"agent":"Nobody","task":"x"}])
        elif 'run cmd' in lu and 'run_command' in tools: call('run_command',command='echo hello-from-shell')
        elif 'dangerous' in lu: call('run_command',command='rm -rf /tmp/zzz-none')
        elif 'write note' in lu: call('write_file',path='notes/a.txt',content='hi there')
        elif 'steal' in lu: call('read_file',path=re.search(r'steal (\S+)',lu).group(1))
        elif 'two things' in lu: call('system_status'); call('list_folder',path='.')
        elif 'protocol' in lu and '<tool>' in sysm: text='<think>hmm</think>Checking. <tool>{"name":"system_status","args":{}}</tool>'
        elif 'slow answer' in lu: text=' '.join(['word']*400); slow=.05
        elif 'fenced code block' in str(lu): text='Added a greeting.\n```python\nprint("Hello from Forge")\n```'
        elif 'Write the final result' in str(lu): text='# Recommendation\n\n**Choose the second model.** It costs least per hour of battery life and handles office work and light editing.\n\n| Model | Battery | Score |\n|---|---|---|\n| A | 7 h | 7.8 |\n| B | 11 h | 8.9 |\n| C | 9 h | 8.1 |\n\n- Buy from a seller with a local warranty.\n- Prices were read from [the shop page](https://example.com/shop).\n'
        elif 'meeting notes' in str(lu): text='## Decisions\n- Launch in three weeks\n\n## Actions\n- **Forge:** registration page by day four'
        else:
            text='On it. The weekly report has three parts: attendance, quality visits and the training plan. I have put the draft in your workspace, and Quill is polishing the summary now.'
            if 'specialist in AETHRON' in sysm: time.sleep(2.5)
        s.send_response(200); s.send_header('content-type','text/event-stream'); s.end_headers()
        def ev(d): s.wfile.write(('data: '+json.dumps({"choices":[{"delta":d}]})+'\n\n').encode()); s.wfile.flush()
        try:
            for w in re.findall(r'\s*\S+\s*?|\s+$',text) or []: ev({"content":w}); time.sleep(slow)
            for c in calls: a=c['function']['arguments']; ev({"tool_calls":[{**c,"function":{"name":c['function']['name'],"arguments":a[:5]}}]}); ev({"tool_calls":[{"index":c['index'],"function":{"arguments":a[5:]}}]})
            s.wfile.write(b'data: [DONE]\n\n')
        except BrokenPipeError: pass
ThreadingHTTPServer(('127.0.0.1',int(sys.argv[1])),H).serve_forever()
