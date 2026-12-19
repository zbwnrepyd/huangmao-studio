"""用 Node 自带运行时验证双榜显示逻辑，不新增生产依赖。"""
import json
import shutil
import subprocess

import pytest

from hm import site


@pytest.mark.skipif(not shutil.which("node"), reason="本机没有 Node")
def test_rank_reading_order_and_evidence():
    payload = site.build_public(json.loads(site.SNAPSHOT.read_text(encoding="utf8")))
    script = """
    const assert=require('node:assert/strict');
    const window={HM_DATA:JSON.parse(require('node:fs').readFileSync(0,'utf8'))};
    const document={querySelector:()=>({})};
    """ + (site.WEB / 'research.js').read_text('utf8') + (site.WEB / 'rank.js').read_text('utf8') + """
    const {boards,categories}=window.HM_DATA;
    for (const [kind,items] of Object.entries(categories)){
      for (const c of items){
        const picks=c.study?c.study.metrics.map((_,i)=>i):c.groups;
        for(const i of picks){
          const data=rankData(c,boards[kind],i,kind);
          assert.ok(data.every((item,k)=>!k||item.value<=data[k-1].value));
          const lead=rankLead(c,data,i,kind,boards[kind][i]);
          assert.ok(lead.includes(data[0].display)||lead.includes('并列'));
          for(const item of data){
            const proof=rankRow(item,1,Math.max(1,data[0].value),kind);
            assert.ok(proof.includes(e(item.source))&&!proof.includes('undefined'));
          }
        }
      }
    }
    const newStudy={id:'office',name:'办公工具',question:'测什么',study:{date:'2026-01-01',source:'https://example.com',credit:'研究团队',config:'同条件',note:'测试边界',metrics:[{label:'完成率',digits:1,unit:'%'}],entries:[['工具 A',90],['工具 B',80]]}};
    const sample=rankData(newStudy,[],0,'product');
    assert.equal(sample[0].display,'90.0%');
    assert.match(rankLead(newStudy,sample,0,'product'),/90.0%/);
    assert.match(rankMethod(newStudy,'product',null,'完成率',newStudy.study.source),/测试边界/);
    const research=categories.product.find(c=>c.id==='research');
    const winner=metric=>rankData(research,boards.product,metric,'product')[0].name;
    assert.match(winner(0),/Gemini/);
    assert.match(winner(1),/Perplexity/);
    assert.equal(rankTime(1044.780145),'17 小时 25 分');
    assert.equal(rankTime(0.5),'30 秒');
    const tie=[{value:90,display:'90%',name:'A'},{value:90,display:'90%',name:'B'}];
    assert.match(rankLead({id:'coding'},tie,0,'model'),/并列第一/);
    """
    subprocess.run(["node", "-e", script], input=json.dumps(payload), text=True, check=True)
