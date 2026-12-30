"""Local browser contract. All requests are intercepted, including iframe requests."""

from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from public_hours.excel import read
from public_hours.files import prepare_files
from public_hours.ims import IMS
from public_hours.login import FORM, HISTORY, SITE

FORM_PAGE = """<!doctype html><meta charset=utf-8>
<select id=ph_emp_id><option>演示律师</option></select>
<input id=project_no readonly><input id=project_name readonly>
<a data-type=searchPbProject onclick="frame('/pick')">查项目</a>
<div id=pnlPbLimit>单人单日上限：12 小时</div>
<input id=ph_date readonly><span lay-type=month lay-ym=2026-3></span>
<table><tr><td lay-ymd=2026-3-12 onclick="ph_date.value='2026-03-12'">12</td></tr></table>
<table id=tableLawyer><tr><td>演示</td><td>演示律师</td><td><input type=text></td><td><textarea></textarea></td></tr></table>
<div id=OfficeFileUpLoad><button onclick="frame('/up')">上传附件</button></div>
<label><input type=checkbox>本人承诺所填报信息属实</label>
<label><input type=checkbox>相关资料本人已保存被查</label>
<button onclick="alert('保存成功！')">保 存</button>
<script>
function frame(path){
 let f=document.createElement('iframe'); f.id='layui-layer-iframe01';f.src=path;document.body.append(f);
 let ok=document.createElement('button');ok.innerText=path=='/pick'?'选择':'确定';
 ok.onclick=()=>{
 let doc=f.contentDocument;
 if(path=='/pick' && doc.querySelector('input:checked')){
 project_no.value=doc.querySelector('#project_no').value;project_name.value='演示项目'
 }else if(doc.querySelector('#done')){
 for(let v of doc.querySelector('[type=file]').files)OfficeFileUpLoad.append(v.name+' 删除 ')
 }
 f.remove();ok.remove()
 };document.body.append(ok)
}
</script>"""
PICK = """<meta charset=utf-8><input id=project_no>
<button onclick="document.querySelector('table').hidden=false">查询</button>
<span class=layui-laypage-count>共 1 条</span>
<table hidden><tr><td><input type=radio></td><td>DEMO-GY-001</td><td>演示项目</td></tr></table>"""
UP = """<meta charset=utf-8><div id=filePickerReady><label for=files>点击选择文件</label>
<input id=files type=file multiple hidden onchange="show(this.files)"></div><div id=selected></div>
<button onclick="selected.id='done';done.innerText+='，2个上传成功'">开始上传</button>
<script>function show(files){selected.innerText='选中'+files.length+'个文件 '+[...files].map(x=>x.name).join(' ')}</script>"""
LIST = """<meta charset=utf-8><span class=layui-laypage-count>共 2 条</span>
<table><tr><td id=idx>1</td><td>机构</td><td>DEMO-GY-001</td><td></td><td>演示律师</td><td>演示律师</td><td>2026-03-12</td><td>2.00</td><td>2026-03-12 咨询</td><td>已审核</td><td></td></tr></table>
<a href="#" onclick="idx.textContent='2'">下一页</a>"""


def test_full_browser(tmp_path):
    pages = {FORM: FORM_PAGE, HISTORY: LIST, SITE + "/pick": PICK, SITE + "/up": UP}
    sample = Path(__file__).resolve().parents[1] / "examples" / "公益小时申报示例.xlsx"
    r = read(sample)[0][1]
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        p = b.new_page()
        p.route(
            "**/*",
            lambda route: (
                route.fulfill(
                    body=pages[route.request.url],
                    content_type="text/html; charset=utf-8",
                )
                if route.request.url in pages
                else route.abort()
            ),
        )
        p.goto(FORM)
        site = IMS(p, {})
        assert len(site.history()) == 2
        with pytest.raises(ValueError, match="单日"):
            site.fill(r, 11)
        assert site.fill(r) == "演示项目"
        assert p.locator("input:checked").count() == 0
        files = prepare_files(r, tmp_path)
        site.upload(files)
        site.save(r, files)
        assert p.locator("input:checked").count() == 2
        b.close()
