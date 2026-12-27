<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Layers, Plus, MessagesSquare, Sparkles, ArrowUp, ArrowUpRight, ChevronLeft, ChevronRight, Download, SlidersHorizontal, Table2, FileSearch, Terminal, ChartNoAxesColumn, Files } from 'lucide-vue-next'
import { steps, money, labels, useWorkspace } from './workspace'

const {sessions,selected,creating,failure,current:s,create,send,go}=useWorkspace()
const filters=computed(()=>labels(s.value.result?.filters))
const pages=computed(()=>Math.max(1,Math.ceil((s.value.result?.total??0)/20)))
const locked=computed(()=>!s.value.sid||s.value.busy||s.value.pending)
const feed=ref<HTMLElement>()
watch(()=>[selected.value,s.value.messages.length,s.value.busy],()=>{
  if(feed.value) feed.value.scrollTop=feed.value.scrollHeight
},{flush:'post'})
function keydown(event:KeyboardEvent){
  if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){
    event.preventDefault()
    if(!locked.value) send()
  }
}
onMounted(create)
</script>

<template>
  <header>
    <div class="brand"><i><Layers :size="24"/></i>契数 <span>合同智能问数</span></div>
    <nav>
      <MessagesSquare/>
      <select aria-label="切换会话" v-model="selected" :disabled="creating">
        <option v-for="item in sessions" :key="item.sid" :value="item.sid">{{ item.title }}</option>
      </select>
      <button class="primary" :disabled="creating" @click="create"><Plus/>新建会话</button>
    </nav>
  </header>
  <div v-if="failure" role="alert">{{failure}} <button @click="create">重试</button></div>
  <main>
    <section class="chat">
      <h2><Sparkles/>智能对话 <small>{{creating?'正在连接…':`${s.messages.filter(m=>m.user).length} 轮对话`}}</small></h2>
      <div class="feed" ref="feed" aria-live="polite">
        <div class="intro" v-if="!s.messages.length">
          <i><Sparkles :size="26"/></i>
          <h1>想查哪些合同？</h1>
          <p>用一句话开始查询，再逐步补充筛选条件。</p>
        </div>
        <details class="steps" :open="true">
          <summary>四步查询示例</summary>
          <button v-for="(step,index) in steps" :key="step" :aria-label="step" :disabled="locked" @click="send(step)">
            <b>0{{index+1}}</b>{{step}}<ArrowUpRight/>
          </button>
        </details>
        <article v-for="(msg,index) in s.messages" :key="index" :class="{user:msg.user,error:msg.error}">
          <Sparkles v-if="!msg.user"/><div>{{msg.text}}<a v-if="msg.url" :href="msg.url" download><Download/>下载文件</a></div>
        </article>
        <p v-if="s.busy">正在处理…</p>
        <div class="actions" v-else-if="s.pending">
          <button class="primary" @click="send('确认替换')">确认替换</button>
          <button @click="send('取消修改')">取消修改</button>
        </div>
      </div>
      <div class="composer">
        <textarea v-model="s.draft" aria-label="输入问题" :disabled="locked" :placeholder="s.pending?'请先确认是否修改条件':'输入合同查询需求…'" @keydown="keydown"></textarea>
        <footer>Enter 发送 · Shift + Enter 换行<button class="primary" aria-label="发送" :disabled="locked||!s.draft.trim()" @click="send()"><ArrowUp/></button></footer>
      </div>
    </section>
    <div class="data">
      <section class="overview">
        <div class="filters"><strong><SlidersHorizontal/>当前筛选条件</strong><span v-if="!filters.length">暂无筛选条件</span><em v-for="item in filters" :key="String(item)">{{item}}</em></div>
        <div class="stats">
          <div><Files/>匹配合同数<strong>{{s.result?.total.toLocaleString()??'—'}} <small>份</small></strong></div>
          <div><ChartNoAxesColumn/>合同总金额（元）<strong>{{s.result?'¥'+money(s.result.amount_cents):'—'}}</strong></div>
        </div>
      </section>
      <section class="results">
        <h2><Table2/>合同明细 <div class="actions">
          <button v-for="fmt in ['CSV','Excel']" :key="fmt" :disabled="locked||!s.result?.total" @click="send(`把这些合同导出为${fmt}`)"><Download/>{{fmt}}</button>
        </div></h2>
        <div class="scroll" :key="s.sid+'-'+s.page+'-'+s.result?.result_id">
          <table>
            <thead><tr><th>合同编号</th><th>合同名称</th><th>年份</th><th>账期</th><th>部门</th><th>金额（元）</th></tr></thead>
            <tbody><tr v-for="r in s.rows" :key="r.id"><td>{{r.code}}</td><td>{{r.name}}</td><td>{{r.year}}</td><td>{{r.terms}}</td><td>{{r.department}}</td><td>{{money(r.amount_cents)}}</td></tr></tbody>
          </table>
          <div v-if="!s.rows.length" class="empty">
            <FileSearch :size="46" stroke-width="1.4"/>
            <strong>{{s.pageError||(s.busy?'正在查询…':s.result?'暂无匹配合同':'等待首次查询')}}</strong>
            <button v-if="s.pageError" @click="go(s.page)">重新加载</button>
            <span v-else>{{s.result?'可在对话中调整筛选条件':'发送问题后，合同明细将在这里显示'}}</span>
          </div>
        </div>
        <footer>共 {{s.result?.total??0}} 条 · 每页 20 条<div class="actions">
          <button aria-label="上一页" :disabled="s.busy||s.page<=1" @click="go(s.page-1)"><ChevronLeft/></button>
          {{s.page}} / {{pages}}
          <button aria-label="下一页" :disabled="s.busy||s.page>=pages" @click="go(s.page+1)"><ChevronRight/></button>
        </div></footer>
      </section>
      <details class="debug"><summary><Terminal/>调试信息</summary>
        <dl v-if="s.trace"><template v-for="(value,key) in s.trace" :key="key"><dt>{{key}}</dt><dd>{{Array.isArray(value)?value.join(' → ')||'—':value}}</dd></template></dl>
        <p v-else>暂无请求记录</p>
      </details>
    </div>
  </main>
</template>
