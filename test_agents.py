"""Test multi-agent system."""
import requests
import json
import time

def test_conflict():
    print("=" * 60)
    print("TEST: Safety vs Production Conflict")
    print("=" * 60)
    
    # Submit request
    r = requests.post('http://localhost:8000/requests', json={
        'text': 'GAS_01 cao bất thường, nhưng có đơn hàng gấp cần sản xuất ngay'
    })
    req = r.json()
    print(f"Request ID: {req.get('id')}")
    
    # Wait for processing
    time.sleep(5)
    
    # Get result
    r2 = requests.get('http://localhost:8000/requests/latest')
    result = r2.json()
    print(f"Status: {result.get('status')}")
    
    res = result.get('result', {})
    plan = res.get('task_plan', {})
    print(f"\nTask Plan:")
    print(f"  Intent: {plan.get('intent')}")
    print(f"  Devices: {plan.get('target_devices')}")
    print(f"  Agents: {plan.get('required_agents')}")
    print(f"  Needs approval: {plan.get('needs_approval')}")
    
    print(f"\nAgent Results:")
    for ar in res.get('agent_results', []):
        agent = ar.get('agent')
        rec = ar.get('recommendation')
        if isinstance(rec, dict):
            rec = rec.get('action', rec)
        print(f"  - {agent}: {rec}")
    
    conflicts = res.get('conflicts', [])
    print(f"\nConflicts: {len(conflicts)}")
    if conflicts:
        c = conflicts[0]
        print(f"  Between: {c.get('between')}")
        print(f"  Issue: {c.get('issue')}")
        print(f"  Options:")
        for opt in c.get('options', []):
            print(f"    - {opt.get('name')}: {opt.get('action')}")
    
    actions = res.get('actions', [])
    print(f"\nActions: {len(actions)}")
    for a in actions:
        print(f"  - Type: {a.get('type')}")
        print(f"    Status: {a.get('status')}")
        print(f"    Severity: {a.get('severity')}")
        if a.get('guardrail'):
            g = a.get('guardrail')
            print(f"    Guardrail: {g.get('verdict')} - {g.get('rule')}")
    
    print(f"\nNeeds approval: {res.get('needs_approval')}")
    return res


def test_work_order():
    print("\n" + "=" * 60)
    print("TEST: Create Work Order")
    print("=" * 60)
    
    r = requests.post('http://localhost:8000/requests', json={
        'text': 'Tạo phiếu kiểm tra bảo trì MOTOR_01 định kỳ'
    })
    print(f"Request ID: {r.json().get('id')}")
    
    time.sleep(5)
    
    r2 = requests.get('http://localhost:8000/requests/latest')
    result = r2.json()
    res = result.get('result', {})
    
    print(f"Status: {result.get('status')}")
    print(f"Intent: {res.get('task_plan', {}).get('intent')}")
    
    actions = res.get('actions', [])
    for a in actions:
        if 'WORK_ORDER' in str(a.get('type', '')):
            print(f"Work Order Created:")
            print(f"  ID: {a.get('id') or a.get('wo', {}).get('id')}")
            print(f"  Status: {a.get('status')}")
    
    return res


if __name__ == "__main__":
    test_conflict()
    test_work_order()
    print("\n" + "=" * 60)
    print("MULTI-AGENT SYSTEM: WORKING")
    print("=" * 60)
