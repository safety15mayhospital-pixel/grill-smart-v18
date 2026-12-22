const $ = (id) => document.getElementById(id);
const state = {
  user: null, categories: [], products: [], settings: {}, openShift: null,
  cart: [], orderType: 'takeaway', activeCategory: 'all', cardSize: 'auto',
  lastOrder: null, inventory: [], customers: [], poller: null, healthPoller: null, clientRequestId: null
};
const typeLabels = {dine_in:'داخل المطعم',takeaway:'تيك أواي',delivery:'دليفري',preorder:'طلب مسبق'};
const statusLabels = {new:'جديد',preparing:'قيد التجهيز',ready:'جاهز',delivered:'تم التسليم',cancelled:'ملغي',returned:'مرتجع'};
const paymentLabels = {cash:'نقدي',card:'بطاقة',wallet:'محفظة إلكترونية',other:'أخرى'};
const moveLabels = {opening:'رصيد افتتاحي',purchase_in:'شراء / استلام',production_out:'صرف إنتاج',sale_out:'خصم بيع',cancel_restore:'إرجاع إلغاء',return_in:'مرتجع مخزون',waste_out:'هالك',purchase_return:'مرتجع مشتريات',adjustment:'تسوية',stocktake:'جرد فعلي'};
const cashKindLabels = {expense:'مصروف',income:'إيراد إضافي',deposit:'إيداع',withdrawal:'سحب'};
const rolePageAccess = {
  admin:['pos','kitchen','orders','customers','products','inventory','recipes','smart-offers','stock-alerts','shifts','reports','settings'],
  manager:['pos','kitchen','orders','customers','products','inventory','recipes','smart-offers','stock-alerts','shifts','reports','settings'],
  cashier:['pos','kitchen','orders','customers','smart-offers','stock-alerts','shifts'],
  kitchen:['kitchen'], inventory:['inventory','recipes','stock-alerts'], accountant:['orders','customers','inventory','recipes','smart-offers','stock-alerts','shifts','reports'], delivery:['orders','customers']
};

async function api(path, options={}) {
  const opts = {...options, headers:{...(options.headers||{})}};
  if (opts.body && typeof opts.body !== 'string') { opts.headers['Content-Type']='application/json'; opts.body=JSON.stringify(opts.body); }
  const response = await fetch(path, opts);
  const data = await response.json().catch(()=>({error:'استجابة غير مفهومة من السيرفر'}));
  if (response.status === 401 && path !== '/api/login') { showLogin(); throw new Error('انتهت جلسة الدخول'); }
  if (!response.ok) throw new Error(data.error || `حدث خطأ (${response.status})`);
  return data;
}
function money(value){return `${Number(value||0).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})} ج.م`;}
function esc(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function localTodayIso(){const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;}
function toast(message,type='success'){
  const node=document.createElement('div');node.className=`toast ${type}`;node.textContent=message;$('toastHost').appendChild(node);setTimeout(()=>node.remove(),3300);
}
function showLogin(){ $('appShell').classList.add('hidden');$('loginScreen').classList.remove('hidden');$('loginPassword').value=''; }
function showApp(){ $('loginScreen').classList.add('hidden');$('appShell').classList.remove('hidden'); }
function setClock(){const d=new Date();$('topDate').textContent=d.toLocaleDateString('ar-EG',{weekday:'long',day:'numeric',month:'long'});}

async function start(){
  setClock();
  try{
    const me=await api('/api/me');
    if(!me.user){showLogin();return;}
    state.user=me.user;
    const boot=await api('/api/bootstrap');
    applyBootstrap(boot);showApp();
    const first=(rolePageAccess[state.user.role]||['pos'])[0];navigate(first);
    await checkHealth();
    if(state.user.role==='admin') autoCheckUpdates();
    state.healthPoller=setInterval(checkHealth,8000);
    state.poller=setInterval(()=>{if(!$('page-kitchen').classList.contains('active-page'))return;loadKitchen(true);},4000);
  }catch(e){if(e.message!=='انتهت جلسة الدخول')toast(e.message,'error');}
}
function applyBootstrap(data){
  state.user=data.user;state.categories=data.categories||[];state.products=data.products||[];state.settings=data.settings||{};state.openShift=data.open_shift;
  $('sideUsername').textContent=state.user.username;$('sideRole').textContent=state.user.role_label;
  state.cardSize=state.settings.menu_card_size||'auto';
  renderCategoryTabs();renderProductGrid();renderCart();fillCategorySelects();
  $('deliveryFeeWrap').classList.toggle('hidden',state.orderType!=='delivery');
  $('customerAddress').classList.toggle('hidden',state.orderType!=='delivery');
  if(!state.openShift && ['admin','manager','cashier'].includes(state.user.role)){toast('لا توجد وردية مفتوحة. افتح الوردية قبل تسجيل البيع.','error');}
  updateShiftUI();
  const allowedPages=rolePageAccess[state.user.role]||['pos'];
  document.querySelectorAll('[data-page]').forEach(b=>{b.classList.toggle('hidden',!allowedPages.includes(b.dataset.page));});
}
async function refreshBootstrap(){const b=await api('/api/bootstrap');applyBootstrap(b);}
async function checkHealth(){try{const h=await api('/api/health');$('serverStatusText').textContent=h.database==='connected'?'قاعدة البيانات متصلة':'قاعدة البيانات غير متاحة';$('databaseHealth').textContent=h.database==='connected'?'متصلة':'غير متصلة';}catch(e){$('serverStatusText').textContent='الاتصال غير متاح';$('databaseHealth').textContent='غير متصلة';}}
function navigate(page){
  const allowed=rolePageAccess[state.user?.role]||['pos'];if(!allowed.includes(page)){toast('ليس لديك صلاحية لفتح هذه الشاشة','error');return;}
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('active-page'));
  $(`page-${page}`).classList.add('active-page');
  document.querySelectorAll('.nav-item').forEach(b=>b.classList.toggle('active',b.dataset.page===page));
  const titles={pos:['الكاشير والبيع','استقبل الطلبات وأنجز البيع بسرعة'],kitchen:['شاشة المطبخ','تابع الطلبات ونفذها بالترتيب'],orders:['الطلبات والفواتير','مراجعة سجل البيع والفواتير'],customers:['إدارة العملاء','ملفات العملاء وسجل تعاملاتهم'],products:['الأصناف والعروض','إدارة قائمة الطعام والأسعار'],inventory:['المخزون والموردون','إدارة الخامات وحركات المخزن والموردين'],recipes:['مكونات الأصناف','إعداد الوصفات وحساب تكلفة كل صنف'],'smart-offers':['العروض والخصومات الذكية','اقتراحات الخصومات حسب الرواقد والصلاحية وتنبيهات رفع الأسعار'],'stock-alerts':['الرواقد والصلاحية','متابعة الخامات المنتهية وقرب الانتهاء والرواقد المرتفعة'],shifts:['الورديات والخزينة','متابعة النقدية وإقفال الوردية'],reports:['التقارير','ملخصات المبيعات والتكلفة والربحية'],settings:['الإعدادات','تهيئة المحل وحماية قاعدة البيانات']};
  $('pageTitle').textContent=titles[page][0];$('pageSubtitle').textContent=titles[page][1];
  if(page==='kitchen')loadKitchen();if(page==='orders')loadOrders();if(page==='customers')loadCustomers();if(page==='products')renderManageProducts();if(page==='inventory')loadInventory();if(page==='recipes')loadRecipes();if(page==='smart-offers')loadSmartOffers();if(page==='stock-alerts')loadStockAlerts();document.querySelector('.app-shell')?.classList.toggle('on-pos',page==='pos');if(page==='shifts')loadShifts();if(page==='reports')loadReport();if(page==='settings')loadSettings();
}

function renderCategoryTabs(){
  const host=$('categoryTabs');host.innerHTML=`<button class="category-chip ${state.activeCategory==='all'?'active':''}" data-category="all">الكل</button>`+state.categories.map(c=>`<button class="category-chip ${String(state.activeCategory)===String(c.id)?'active':''}" data-category="${c.id}">${esc(c.name)}</button>`).join('');
  host.querySelectorAll('[data-category]').forEach(b=>b.addEventListener('click',()=>{state.activeCategory=b.dataset.category==='all'?'all':Number(b.dataset.category);renderCategoryTabs();renderProductGrid();}));
}
function filteredProducts(){const term=$('productSearch').value.trim().toLowerCase();return state.products.filter(p=>(state.activeCategory==='all'||Number(p.category_id)===Number(state.activeCategory))&&(!term||p.name.toLowerCase().includes(term)));}
function renderProductGrid(){
  const items=filteredProducts();$('productCount').textContent=`${items.length} صنف`;
  const grid=$('productGrid');grid.className=`product-grid ${state.cardSize==='large'?'size-large':state.cardSize==='small'?'size-small':''}`;
  if(!items.length){grid.innerHTML='<div class="empty-state">لا توجد أصناف في هذا القسم. أضف الأصناف من شاشة الأصناف والعروض.</div>';return;}
  const showImages=state.settings.show_images!=='0';
  grid.innerHTML=items.map(p=>`<button class="product-card ${p.is_offer?'is-offer-temu':''}" data-add-product="${p.id}">${p.is_offer?'<span class="temu-offer-badge">🔥 عرض ساخن</span>':''}${showImages?`<div class="product-image">${p.image_url?`<img src="${esc(p.image_url)}" alt="${esc(p.name)}" loading="lazy">`:'🍢'}</div>`:''}<div class="product-card-body"><strong>${esc(p.name)}</strong><small>${esc(p.sell_unit||'قطعة')}${p.is_offer?' · عرض':''}</small><span class="product-price">${money(p.price)}</span></div><span class="add-product">+</span></button>`).join('');
  grid.querySelectorAll('[data-add-product]').forEach(b=>b.addEventListener('click',()=>addToCart(Number(b.dataset.addProduct))));
}
function addToCart(id){const p=state.products.find(x=>Number(x.id)===id);if(!p)return;const row=state.cart.find(x=>x.product_id===id);if(row)row.qty=Number((row.qty+1).toFixed(3));else state.cart.push({product_id:id,name:p.name,qty:1,unit_price:Number(p.price),unit:p.sell_unit||'قطعة',is_weighted:!!p.is_weighted});renderCart();}
function cartTotals(){const subtotal=state.cart.reduce((s,x)=>s+x.qty*x.unit_price,0);const discount=Math.max(0,Number($('discountInput').value||0));const fee=state.orderType==='delivery'?Math.max(0,Number($('deliveryFeeInput').value||0)):0;return {subtotal,discount,fee,total:Math.max(0,subtotal-discount+fee)};}
function renderCart(){
  const host=$('cartItems');
  if(!state.cart.length){host.innerHTML='<div class="cart-empty"><span>🛒</span><strong>الطلب فارغ</strong><small>اختر أصنافًا من القائمة لإضافتها هنا</small></div>';}
  else host.innerHTML=state.cart.map((x,i)=>`<div class="cart-row"><div><span class="cart-row-name">${esc(x.name)}</span><span class="cart-row-price">${money(x.unit_price)} / ${esc(x.unit)} · ${money(x.qty*x.unit_price)}</span></div><div class="cart-controls"><button class="qty-btn" data-qty-down="${i}">−</button>${x.is_weighted?`<input class="qty-edit" data-qty-edit="${i}" type="number" min="0.001" step="0.001" value="${x.qty}" aria-label="الوزن أو الكمية">`:`<span class="qty-value">${x.qty}</span>`}<button class="qty-btn" data-qty-up="${i}">+</button><button class="remove-item" data-remove="${i}" title="حذف">×</button></div></div>`).join('');
  host.querySelectorAll('[data-qty-down]').forEach(b=>b.addEventListener('click',()=>{const x=state.cart[Number(b.dataset.qtyDown)];if(!x)return;x.qty=Math.max(0,Number((x.qty-1).toFixed(3)));if(!x.qty)state.cart.splice(Number(b.dataset.qtyDown),1);renderCart();}));
  host.querySelectorAll('[data-qty-up]').forEach(b=>b.addEventListener('click',()=>{state.cart[Number(b.dataset.qtyUp)].qty=Number((state.cart[Number(b.dataset.qtyUp)].qty+1).toFixed(3));renderCart();}));
  host.querySelectorAll('[data-qty-edit]').forEach(b=>b.addEventListener('change',()=>{const i=Number(b.dataset.qtyEdit);const qty=Number(b.value);if(!Number.isFinite(qty)||qty<=0){state.cart.splice(i,1);}else{state.cart[i].qty=Number(qty.toFixed(3));}renderCart();}));
  host.querySelectorAll('[data-remove]').forEach(b=>b.addEventListener('click',()=>{state.cart.splice(Number(b.dataset.remove),1);renderCart();}));
  const t=cartTotals();$('subtotalValue').textContent=money(t.subtotal);$('discountValue').textContent=money(t.discount);$('totalValue').innerHTML=`${t.total.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})} <small>ج.م</small>`;
  $('completeOrderBtn').disabled=!state.cart.length||!state.openShift;
}
function setOrderType(type){state.orderType=type;document.querySelectorAll('.type-btn').forEach(b=>b.classList.toggle('selected',b.dataset.type===type));$('ticketOrderType').textContent=typeLabels[type];$('deliveryFeeWrap').classList.toggle('hidden',type!=='delivery');$('customerAddress').classList.toggle('hidden',type!=='delivery');renderCart();}
async function completeOrder(){
  if(!state.cart.length)return;if(!state.openShift){toast('افتح الوردية أولاً','error');navigate('shifts');return;}
  const btn=$('completeOrderBtn');btn.disabled=true;btn.textContent='جارٍ الحفظ على السيرفر...';
  if(!state.clientRequestId){const bytes=new Uint8Array(16);if(window.crypto?.getRandomValues)window.crypto.getRandomValues(bytes);else for(let i=0;i<bytes.length;i++)bytes[i]=Math.floor(Math.random()*256);state.clientRequestId=[...bytes].map(x=>x.toString(16).padStart(2,'0')).join('');}
  const payload={client_request_id:state.clientRequestId,order_type:state.orderType,items:state.cart.map(x=>({product_id:x.product_id,qty:x.qty})),customer_name:$('customerName').value.trim(),customer_phone:$('customerPhone').value.trim(),address:$('customerAddress').value.trim(),notes:$('orderNotes').value.trim(),discount:Number($('discountInput').value||0),delivery_fee:state.orderType==='delivery'?Number($('deliveryFeeInput').value||0):0,payment_method:$('paymentMethod').value};
  try{
    const saved=await api('/api/orders',{method:'POST',body:payload});
    const detail=await api(`/api/orders/${saved.order_id}`);
    state.lastOrder={...detail.order,items:detail.items};state.clientRequestId=null;
    state.cart=[];$('customerName').value='';$('customerPhone').value='';$('customerAddress').value='';$('orderNotes').value='';$('discountInput').value='0';$('deliveryFeeInput').value='0';renderCart();
    await refreshBootstrap();await showReceipt(state.lastOrder);toast(`تم حفظ الطلب رقم ${saved.order_no} بنجاح`);
  }catch(e){toast(e.message,'error');}
  finally{btn.disabled=!state.cart.length||!state.openShift;btn.innerHTML='تأكيد وحفظ الطلب <span>←</span>';}
}
function normalizeEgyptPhone(raw){let n=String(raw||'').replace(/\D/g,'');if(n.startsWith('00'))n=n.slice(2);if(n.startsWith('0'))n='20'+n.slice(1);if(n.length===10&&n.startsWith('1'))n='20'+n;return n;}
function openWhatsAppChat(rawPhone,text=''){const phone=normalizeEgyptPhone(rawPhone);if(!phone){const entered=prompt('أدخل رقم موبايل العميل (مثال: 01012345678):','');if(!entered)return;const p2=normalizeEgyptPhone(entered);if(!p2){toast('رقم الهاتف غير صحيح','error');return;}window.open(`https://wa.me/${p2}${text?'?text='+encodeURIComponent(text):''}`,'_blank','noopener');return;}window.open(`https://wa.me/${phone}${text?'?text='+encodeURIComponent(text):''}`,'_blank','noopener');}
function waUrl(order){const phone=normalizeEgyptPhone(order.customer_phone);if(!phone)return null;const settings=state.settings;const items=(order.items||[]).map(x=>`• ${x.name_snapshot} × ${x.qty} = ${Number(x.line_total).toFixed(2)} ج.م`).join('\n');let msg=settings.whatsapp_template||'أهلاً بحضرتك\nرقم طلبك: {order_no}\n{items}\nالإجمالي: {total} جنيه';msg=msg.replaceAll('{shop_name}',settings.shop_name||'مشويات سمارت').replaceAll('{order_no}',order.order_no).replaceAll('{items}',items).replaceAll('{total}',Number(order.total).toFixed(2));return `https://wa.me/${phone}?text=${encodeURIComponent(msg)}`;}
async function showReceipt(order){
  const items=(order.items||[]).map(x=>`${x.name_snapshot}  × ${x.qty}\n${Number(x.line_total).toFixed(2)} ج.م`).join('\n');
  const receipt=`${state.settings.shop_name||'مشويات سمارت'}\n${state.settings.shop_address||''}\n${state.settings.shop_phone||''}\n--------------------------------\nرقم الطلب: ${order.order_no}\nنوع الطلب: ${typeLabels[order.order_type]||order.order_type}\nالتاريخ: ${new Date(order.created_at).toLocaleString('ar-EG')}\nالعميل: ${order.customer_name||'عميل نقدي'}\n--------------------------------\n${items}\n--------------------------------\nالإجمالي قبل الخصم: ${Number(order.subtotal).toFixed(2)}\nالخصم: ${Number(order.discount).toFixed(2)}\nالتوصيل: ${Number(order.delivery_fee).toFixed(2)}\nالإجمالي: ${Number(order.total).toFixed(2)} جنيه\nالدفع: ${paymentLabels[order.payment_method]}\n\nشكراً لزيارتكم ❤️`;
  const wa=waUrl(order);
  $('modalContent').innerHTML=`<div class="modal-title"><h3>تم حفظ الطلب بنجاح</h3><button class="icon-btn" id="closeModal">×</button></div><div class="receipt-preview">${esc(receipt)}</div><div class="receipt-number">${esc(order.order_no)}</div><p class="muted" style="text-align:center;font-size:10px">رقم الدور الخاص بالعميل</p><div class="receipt-actions"><button class="btn btn-primary" id="printReceiptBtn">طباعة الفاتورة</button>${wa?'<button class="btn btn-soft" id="waReceiptBtn">فتح واتساب</button>':'<button class="btn btn-soft" id="waReceiptBtn" disabled>أضف رقم العميل للواتساب</button>'}<button class="btn btn-soft" id="newOrderBtn">طلب جديد</button></div><div class="notice">تم حفظ الطلب على قاعدة البيانات. فتح واتساب لا يعني إرسال الرسالة؛ راجعها واضغط إرسال من واتساب.</div>`;
  $('modalBackdrop').classList.remove('hidden');$('closeModal').onclick=closeModal;$('newOrderBtn').onclick=closeModal;$('printReceiptBtn').onclick=()=>window.print();$('waReceiptBtn').onclick=()=>{if(wa)window.open(wa,'_blank','noopener');};
}
function closeModal(){$('modalBackdrop').classList.add('hidden');$('modalContent').innerHTML='';}

async function loadKitchen(silent=false){try{const d=await api('/api/kitchen');const groups={new:[],preparing:[],ready:[]};d.items.forEach(x=>groups[x.order.status]?.push(x));
  $('newOrdersCount').textContent=groups.new.length;$('preparingOrdersCount').textContent=groups.preparing.length;$('readyOrdersCount').textContent=groups.ready.length;$('kitchenCount').textContent=groups.new.length+groups.preparing.length;
  const map={new:'kitchenNew',preparing:'kitchenPreparing',ready:'kitchenReady'};
  Object.entries(groups).forEach(([status,items])=>{$(map[status]).innerHTML=items.length?items.map(x=>kitchenCard(x,status)).join(''):'<div class="empty-state">لا توجد طلبات</div>';});
  document.querySelectorAll('[data-kitchen-status]').forEach(b=>b.addEventListener('click',async()=>{try{await api(`/api/orders/${b.dataset.orderId}/status`,{method:'PATCH',body:{status:b.dataset.kitchenStatus}});loadKitchen(true);}catch(e){toast(e.message,'error');}}));
  }catch(e){if(!silent)toast(e.message,'error');}}
function kitchenCard(data,status){const o=data.order;const btn=status==='new'?'<button class="btn btn-primary" data-kitchen-status="preparing" data-order-id="'+o.id+'">بدء التجهيز</button>':status==='preparing'?'<button class="btn btn-primary" data-kitchen-status="ready" data-order-id="'+o.id+'">تحديد كجاهز ✓</button>':'<button class="btn btn-soft" data-kitchen-status="delivered" data-order-id="'+o.id+'">تم التسليم</button>';return `<div class="kitchen-card"><div class="kitchen-card-head"><strong class="kitchen-number">#${esc(o.order_no)}</strong><span class="kitchen-time">${new Date(o.created_at).toLocaleTimeString('ar-EG',{hour:'2-digit',minute:'2-digit'})}</span></div><div class="kitchen-customer">${esc(o.customer_name||typeLabels[o.order_type]||'طلب')}</div>${data.items.map(i=>`<div class="kitchen-item"><span>${esc(i.name_snapshot)} ${i.notes?`<small>(${esc(i.notes)})</small>`:''}</span><b>× ${i.qty} ${esc(i.unit_snapshot)}</b></div>`).join('')}${o.notes?`<div class="kitchen-note">ملاحظة: ${esc(o.notes)}</div>`:''}${btn}</div>`;}

async function loadOrders(){const date=$('ordersDate').value||localTodayIso();try{const d=await api(`/api/orders?date=${encodeURIComponent(date)}`);$('ordersTable').innerHTML=d.items.length?d.items.map(o=>`<tr><td><strong>#${esc(o.order_no)}</strong></td><td>${new Date(o.created_at).toLocaleTimeString('ar-EG',{hour:'2-digit',minute:'2-digit'})}</td><td>${esc(o.customer_name||'—')}</td><td>${typeLabels[o.order_type]}</td><td><strong>${money(o.total)}</strong></td><td>${paymentLabels[o.payment_method]}</td><td><span class="status-badge status-${o.status}">${statusLabels[o.status]}</span></td><td>${esc(o.cashier)}</td><td><button class="small-action" data-order-detail="${o.id}">التفاصيل</button> ${o.customer_phone?`<button class="small-action" style="background:#e8f8ee;color:#1b7a43" data-order-wa="${o.id}">واتساب</button>`:""}</td></tr>`).join(''):'<tr><td colspan="9" class="table-empty">لا توجد طلبات في هذا التاريخ</td></tr>';document.querySelectorAll('[data-order-detail]').forEach(b=>b.addEventListener('click',()=>showOrderDetail(Number(b.dataset.orderDetail))));document.querySelectorAll('[data-order-wa]').forEach(b=>b.addEventListener('click',async()=>{try{const det=await api(`/api/orders/${b.dataset.orderWa}`);const url=waUrl({...det.order,items:det.items});if(url)window.open(url,'_blank','noopener');else toast('لا يوجد رقم هاتف للطلب','error');}catch(e){toast(e.message,'error');}}));}catch(e){toast(e.message,'error');}}
async function showOrderDetail(id){try{const d=await api(`/api/orders/${id}`);const o=d.order;o.items=d.items;const rows=d.items.map(i=>`<div class="kitchen-item"><span>${esc(i.name_snapshot)} × ${i.qty} ${esc(i.unit_snapshot||'')}</span><b>${money(i.line_total)}</b></div>`).join('');const wa=waUrl(o);const canCancel=['admin','manager'].includes(state.user?.role)&&!['cancelled','returned'].includes(o.status);const canDeliver=o.status==='ready'&&['admin','manager','cashier','delivery'].includes(state.user?.role);$('modalContent').innerHTML=`<div class="modal-title"><h3>تفاصيل الطلب #${esc(o.order_no)}</h3><button class="icon-btn" id="closeModal">×</button></div><div class="detail-meta"><p>العميل: ${esc(o.customer_name||'—')} ${o.customer_phone?`(${esc(o.customer_phone)})`:''} · ${typeLabels[o.order_type]}</p>${o.address?`<p>العنوان: ${esc(o.address)}</p>`:''}${o.driver_name?`<p>المندوب: ${esc(o.driver_name)} ${o.delivery_collected?'(تم التحصيل)':''}</p>`:''}${rows}<hr><p>الإجمالي قبل الخصم: ${money(o.subtotal)}</p><p>الخصم: ${money(o.discount)}</p>${Number(o.delivery_fee)>0?`<p>رسوم التوصيل: ${money(o.delivery_fee)}</p>`:''}<h3>الإجمالي: ${money(o.total)}</h3><p>الدفع: ${paymentLabels[o.payment_method]} · الحالة: <span class="status-badge status-${o.status}">${statusLabels[o.status]}</span></p>${o.notes?`<p>ملاحظات: ${esc(o.notes)}</p>`:''}${o.cancelled_reason?`<p class="danger-text">سبب الإلغاء/المرتجع: ${esc(o.cancelled_reason)}</p>`:''}</div><div class="receipt-actions"><button class="btn btn-primary" id="printDetailBtn">طباعة</button>${wa?'<button class="btn btn-soft" id="waDetailBtn">واتساب</button>':''}${canDeliver?'<button class="btn btn-soft" id="markDeliveredBtn">تأكيد التسليم</button>':''}${canCancel?'<button class="btn btn-danger" id="cancelOrderBtn">إلغاء / مرتجع</button>':''}</div>`;$('modalBackdrop').classList.remove('hidden');$('closeModal').onclick=closeModal;$('printDetailBtn').onclick=()=>{showReceipt(o)};if(wa)$('waDetailBtn').onclick=()=>window.open(wa,'_blank','noopener');if(canDeliver)$('markDeliveredBtn').onclick=async()=>{const driver=o.order_type==='delivery'?(prompt('اسم مندوب التوصيل (اختياري)',o.driver_name||'')||''):'';try{await api(`/api/orders/${o.id}/status`,{method:'PATCH',body:{status:'delivered',driver_name:driver,delivery_collected:o.order_type==='delivery'}});toast('تم تأكيد تسليم الطلب');closeModal();loadOrders();loadKitchen(true);}catch(e){toast(e.message,'error');}};if(canCancel)$('cancelOrderBtn').onclick=async()=>{const target=o.status==='delivered'?'returned':'cancelled';const reason=prompt(target==='returned'?'سبب المرتجع:':'سبب الإلغاء:');if(!reason||!reason.trim())return;try{const r=await api(`/api/orders/${o.id}/status`,{method:'PATCH',body:{status:target,reason:reason.trim()}});toast(r.stock_restored?'تم إلغاء الطلب وإرجاع مكونات الوصفة للمخزون':'تم تحديث حالة الطلب بنجاح');closeModal();loadOrders();loadKitchen(true);}catch(e){toast(e.message,'error');}};}catch(e){toast(e.message,'error');}}

function fillCategorySelects(){const opts=state.categories.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('');$('newProductCategory').innerHTML=opts;$('recipeProduct').innerHTML=state.products.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');}
function renderManageProducts(){const term=$('manageProductSearch').value.trim().toLowerCase();const items=state.products.filter(p=>!term||p.name.toLowerCase().includes(term));$('manageProductCount').textContent=`${items.length} صنف`;const host=$('manageProductsGrid');host.innerHTML=items.length?items.map(p=>`<div class="manage-product-card"><strong>${esc(p.name)}</strong><small>${esc(p.category_name||state.categories.find(c=>c.id===p.category_id)?.name||'بدون قسم')} · ${esc(p.sell_unit)}</small><b>${money(p.price)}</b><div class="manage-product-actions"><button class="small-action" data-edit-product="${p.id}">تعديل</button><button class="small-action" data-disable-product="${p.id}">إيقاف</button></div></div>`).join(''):'<div class="empty-state">لا توجد أصناف مسجلة</div>';
  host.querySelectorAll('[data-edit-product]').forEach(b=>b.onclick=()=>editProduct(Number(b.dataset.editProduct)));host.querySelectorAll('[data-disable-product]').forEach(b=>b.onclick=()=>disableProduct(Number(b.dataset.disableProduct)));}
function editProduct(id){const p=state.products.find(x=>x.id===id);if(!p)return;$('newProductName').value=p.name;$('newProductCategory').value=p.category_id||'';$('newProductPrice').value=p.price;$('newProductCost').value=p.cost;$('newProductUnit').value=p.sell_unit;$('newProductKind').value=p.is_offer?'offer':p.is_weighted?'weighted':'normal';$('productFormCard').dataset.editId=id;$('productFormCard').classList.remove('hidden');window.scrollTo({top:0,behavior:'smooth'});}
async function saveProduct(){$('productFormError').textContent='';const rawPrice=$('newProductPrice').value.trim();if(rawPrice===''){ $('productFormError').textContent='أدخل سعر البيع';return;}const id=$('productFormCard').dataset.editId;const kind=$('newProductKind').value;const body={name:$('newProductName').value.trim(),category_id:$('newProductCategory').value||null,price:Number(rawPrice),cost:Number($('newProductCost').value||0),sell_unit:$('newProductUnit').value.trim()||'قطعة',is_weighted:kind==='weighted',is_offer:kind==='offer'};try{if(id)await api(`/api/products/${id}`,{method:'PUT',body});else await api('/api/products',{method:'POST',body});$('productFormCard').classList.add('hidden');delete $('productFormCard').dataset.editId;['newProductName','newProductPrice','newProductCost'].forEach(x=>$(x).value='');$('newProductCost').value='0';$('newProductUnit').value='قطعة';await refreshBootstrap();renderManageProducts();toast('تم حفظ بيانات الصنف');}catch(e){$('productFormError').textContent=e.message;}}
async function disableProduct(id){if(!confirm('سيتم إيقاف الصنف وإخفاؤه من الكاشير، مع الاحتفاظ بالفواتير السابقة. متابعة؟'))return;try{await api(`/api/products/${id}`,{method:'DELETE'});await refreshBootstrap();renderManageProducts();toast('تم إيقاف الصنف');}catch(e){toast(e.message,'error');}}
async function saveCategory(){try{await api('/api/categories',{method:'POST',body:{name:$('newCategoryName').value.trim()}});$('newCategoryName').value='';$('categoryFormCard').classList.add('hidden');await refreshBootstrap();renderManageProducts();toast('تم إضافة القسم');}catch(e){$('categoryFormError').textContent=e.message;}}

async function loadCustomers(){const q=$('customerSearch').value.trim();try{const d=await api(`/api/customers?q=${encodeURIComponent(q)}`);state.customers=d.items;$('customersCount').textContent=`${d.items.length} عميل`;$('customersTable').innerHTML=d.items.length?d.items.map(c=>`<tr><td>${esc(c.code)}</td><td><strong>${esc(c.name)}</strong></td><td>${esc(c.phone||'—')}</td><td>${esc(c.area||'—')}</td><td>${c.orders_count}</td><td>${money(c.total_spent)}</td><td>${c.last_order_at?new Date(c.last_order_at).toLocaleDateString('ar-EG'):'—'}</td><td><button class="small-action" data-customer-detail="${c.id}">التفاصيل</button> ${c.phone?`<button class="small-action" style="background:#e8f8ee;color:#1b7a43" data-customer-wa="${esc(c.phone)}" data-customer-name="${esc(c.name)}">واتساب</button>`:""}</td></tr>`).join(''):'<tr><td colspan="8" class="table-empty">لا يوجد عملاء مطابقون</td></tr>';document.querySelectorAll('[data-customer-detail]').forEach(b=>b.onclick=()=>showCustomerDetail(Number(b.dataset.customerDetail)));document.querySelectorAll('[data-customer-wa]').forEach(b=>b.onclick=()=>openWhatsAppChat(b.dataset.customerWa,`أهلاً أ/ ${b.dataset.customerName}، نتواصل مع حضرتك من ${state.settings.shop_name||'مشويات سمارت'} ❤️`));}catch(e){toast(e.message,'error');}}
async function showCustomerDetail(id){try{const d=await api(`/api/customers/${id}`);const c=d.customer;const addrHtml=d.addresses.length?d.addresses.map(a=>`<div class="kitchen-item"><span><b>${esc(a.label)}</b>: ${esc(a.area?a.area+' — ':'')}${esc(a.address)}</span></div>`).join(''):'<small class="muted">لا توجد عناوين إضافية بعد</small>';const ordHtml=d.orders.length?d.orders.slice(0,15).map(o=>`<div class="kitchen-item"><span>#${esc(o.order_no)} · ${esc(o.order_date)} · ${statusLabels[o.status]}</span><b>${money(o.total)}</b></div>`).join(''):'<small class="muted">لا توجد فواتير مسجلة</small>';$('modalContent').innerHTML=`<div class="modal-title"><h3>ملف العميل: ${esc(c.name)}</h3><button class="icon-btn" id="closeModal">×</button></div><div class="detail-meta"><p>الكود: ${esc(c.code)} · الهاتف: ${esc(c.phone||'—')}</p><p>الطلبات: <b>${c.orders_count}</b> · إجمالي التعاملات: <b>${money(c.total_spent)}</b></p><hr><h4>العناوين</h4>${c.address?`<div class="kitchen-item"><span><b>رئيسي</b>: ${esc(c.area?c.area+' — ':'')}${esc(c.address)}</span></div>`:''}${addrHtml}<div class="form-grid" style="margin-top:8px"><input id="extraAddrLabel" placeholder="التسمية (مثال: العمل)"><input id="extraAddrArea" placeholder="المنطقة"><input id="extraAddrText" placeholder="العنوان التفصيلي"></div><button class="btn btn-soft" id="addExtraAddrBtn" style="margin-top:6px">＋ إضافة عنوان</button><hr><h4>آخر الفواتير</h4>${ordHtml}</div>`;$('modalBackdrop').classList.remove('hidden');$('closeModal').onclick=closeModal;$('addExtraAddrBtn').onclick=async()=>{const address=$('extraAddrText').value.trim();if(!address){toast('اكتب العنوان','error');return;}try{await api(`/api/customers/${id}/addresses`,{method:'POST',body:{label:$('extraAddrLabel').value.trim()||'عنوان إضافي',area:$('extraAddrArea').value.trim(),address}});toast('تم إضافة العنوان');showCustomerDetail(id);}catch(e){toast(e.message,'error');}};}catch(e){toast(e.message,'error');}}
async function saveCustomer(){const body={name:$('newCustomerName').value.trim(),phone:$('newCustomerPhone').value.trim(),area:$('newCustomerArea').value.trim(),address:$('newCustomerAddress').value.trim()};try{await api('/api/customers',{method:'POST',body});$('customerFormCard').classList.add('hidden');['newCustomerName','newCustomerPhone','newCustomerArea','newCustomerAddress'].forEach(x=>$(x).value='');loadCustomers();toast('تم حفظ العميل');}catch(e){$('customerFormError').textContent=e.message;}}

async function loadInventory(){try{const [d,sup,mov]=await Promise.all([api('/api/inventory'),api('/api/suppliers'),api('/api/inventory/movements')]);state.inventory=d.items;$('inventoryCount').textContent=`${d.items.length} خامة`;const _expiryBadge=(exp)=>{if(!exp)return '<span class="muted">—</span>';const today=new Date();today.setHours(0,0,0,0);const dt=new Date(exp+'T00:00:00');const days=Math.round((dt-today)/86400000);if(days<0)return `<span class="status-badge status-cancelled" title="منتهية">${esc(exp)} (منتهية)</span>`;if(days<=7)return `<span class="status-badge status-preparing" title="قريبة الانتهاء">${esc(exp)} (${days} يوم)</span>`;return `<span class="status-badge status-ready">${esc(exp)}</span>`;};
  $('inventoryTable').innerHTML=d.items.length?d.items.map(i=>`<tr><td><strong>${esc(i.name)}</strong></td><td>${Number(i.stock).toLocaleString('en-US')}</td><td>${esc(i.unit)}</td><td>${Number(i.min_stock).toLocaleString('en-US')}</td><td>${money(i.unit_cost)}</td><td>${esc(i.production_date||'—')}</td><td>${_expiryBadge(i.expiry_date)}</td><td><span class="status-badge ${i.stock<=i.min_stock?'status-cancelled':'status-ready'}">${i.stock<=i.min_stock?'مخزون منخفض':'متاح'}</span></td><td style="display:flex;gap:4px"><button class="small-action" data-edit-dates="${i.id}">تواريخ</button><button class="small-action" data-adjust-stock="${i.id}">تسوية</button></td></tr>`).join(''):'<tr><td colspan="9" class="table-empty">لا توجد خامات مسجلة</td></tr>';
  document.querySelectorAll('[data-edit-dates]').forEach(b=>b.onclick=()=>{const item=d.items.find(x=>Number(x.id)===Number(b.dataset.editDates));if(item)openDatesModal(item);});
  $('suppliersTable').innerHTML=sup.items.length?sup.items.map(s=>`<tr><td><strong>${esc(s.name)}</strong></td><td>${esc(s.phone||'—')}</td><td>${esc(s.address||'—')}</td><td>${money(s.balance||0)}</td><td>${esc(s.notes||'—')}</td></tr>`).join(''):'<tr><td colspan="5" class="table-empty">لا يوجد موردون مسجلون</td></tr>';
  $('stockMovementsTable').innerHTML=mov.items.length?mov.items.slice(0,50).map(m=>`<tr><td>${new Date(m.created_at).toLocaleString('ar-EG')}</td><td>${esc(m.item_name)}</td><td>${moveLabels[m.movement_type]||esc(m.movement_type)}</td><td>${Number(m.qty).toLocaleString('en-US')} ${esc(m.unit)}</td><td>${esc(m.reference||'—')}</td><td>${esc(m.note||'—')}</td><td>${esc(m.username||'—')}</td></tr>`).join(''):'<tr><td colspan="7" class="table-empty">لا توجد حركات</td></tr>';
  $('recipeProduct').innerHTML=state.products.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');$('recipeLines').innerHTML='';document.querySelectorAll('[data-adjust-stock]').forEach(b=>b.onclick=()=>adjustStock(Number(b.dataset.adjustStock)));}catch(e){toast(e.message,'error');}}
async function saveInventory(){$('inventoryFormError').textContent='';const body={name:$('newStockName').value.trim(),unit:$('newStockUnit').value.trim(),stock:Number($('newStockQty').value),min_stock:Number($('newStockMin').value),unit_cost:Number($('newStockCost').value),production_date:$('newStockProdDate').value||'',expiry_date:$('newStockExpiryDate').value||''};try{await api('/api/inventory',{method:'POST',body});$('inventoryFormCard').classList.add('hidden');['newStockName'].forEach(x=>$(x).value='');await loadInventory();toast('تم حفظ الخامة');}catch(e){$('inventoryFormError').textContent=e.message;}}
async function saveSupplier(){$('supplierFormError').textContent='';const body={name:$('newSupplierName').value.trim(),phone:$('newSupplierPhone').value.trim(),address:$('newSupplierAddress').value.trim(),balance:Number($('newSupplierBalance').value||0),notes:$('newSupplierNotes').value.trim()};try{await api('/api/suppliers',{method:'POST',body});$('supplierFormCard').classList.add('hidden');['newSupplierName','newSupplierPhone','newSupplierAddress','newSupplierNotes'].forEach(x=>$(x).value='');$('newSupplierBalance').value='0';await loadInventory();toast('تم حفظ المورد');}catch(e){$('supplierFormError').textContent=e.message;}}
async function adjustStock(id){const item=state.inventory.find(x=>x.id===id);if(!item)return;$('modalContent').innerHTML=`<div class="modal-title"><h3>حركة مخزون: ${esc(item.name)}</h3><button class="icon-btn" id="closeModal">×</button></div><p class="muted">الرصيد الحالي: <b>${item.stock} ${esc(item.unit)}</b></p><div class="form-grid"><label>نوع الحركة<select id="adjType"><option value="purchase_in">شراء / استلام (+)</option><option value="production_out">صرف إنتاج (−)</option><option value="waste_out">هالك (−)</option><option value="purchase_return">مرتجع مشتريات (−)</option><option value="return_in">مرتجع للمخزون (+)</option><option value="adjustment">تسوية (+ / −)</option><option value="stocktake">جرد فعلي (الرصيد الجديد)</option></select></label><label>الكمية<input id="adjQty" type="number" step="0.001" placeholder="أدخل الكمية"></label><label>المرجع (اختياري)<input id="adjRef" placeholder="PO-001"></label><label>ملاحظة / سبب<input id="adjNote" value="جرد فعلي"></label></div><div class="form-footer"><button class="btn btn-primary" id="saveAdjBtn">تسجيل الحركة</button><button class="btn btn-soft" id="cancelAdjBtn">إلغاء</button></div><div id="adjError" class="form-error"></div>`;$('modalBackdrop').classList.remove('hidden');$('closeModal').onclick=closeModal;$('cancelAdjBtn').onclick=closeModal;$('saveAdjBtn').onclick=async()=>{try{const r=await api('/api/inventory/adjust',{method:'POST',body:{inventory_item_id:id,movement_type:$('adjType').value,qty:Number($('adjQty').value),reference:$('adjRef').value.trim(),note:$('adjNote').value.trim()}});closeModal();await loadInventory();toast(`تم تسجيل الحركة — الرصيد الجديد: ${r.new_stock} ${item.unit}`);}catch(e){$('adjError').textContent=e.message;}};}
function calcCurrentRecipeCost(){return [...$('recipeLines').querySelectorAll('.recipe-line')].reduce((sum,row)=>{const iid=Number(row.querySelector('select').value);const qty=Number(row.querySelector('input').value)||0;const inv=state.inventory.find(i=>Number(i.id)===iid);return sum+(inv?qty*Number(inv.unit_cost||0):0);},0);}
function recalcRecipeSummary(source='lines'){const cost=Number(calcCurrentRecipeCost().toFixed(2));const totalEl=$('recipeTotalCost'),marginEl=$('recipeMarginInput'),priceEl=$('recipeSellPriceInput'),profitEl=$('recipeUnitProfit');if(!totalEl||!marginEl||!priceEl||!profitEl)return;totalEl.textContent=money(cost);let price=Number(priceEl.value)||0,margin=Number(marginEl.value)||0;if(source==='init'){const prod=state.products.find(p=>Number(p.id)===Number($('recipeProduct').value));price=prod?Number(prod.price||0):0;priceEl.value=price.toFixed(2);margin=cost>0?Number((((price-cost)/cost)*100).toFixed(1)):40;marginEl.value=margin;}else if(source==='margin'){price=cost>0?Number((cost*(1+margin/100)).toFixed(2)):price;priceEl.value=price.toFixed(2);}else if(source==='price'){margin=cost>0?Number((((price-cost)/cost)*100).toFixed(1)):0;marginEl.value=margin;}else{if(cost>0&&price<=0){price=Number((cost*(1+margin/100)).toFixed(2));priceEl.value=price.toFixed(2);}else if(cost>0){margin=Number((((price-cost)/cost)*100).toFixed(1));marginEl.value=margin;}}const profit=Number((price-cost).toFixed(2));profitEl.textContent=money(profit);profitEl.classList.toggle('profit-pos',profit>=0);profitEl.classList.toggle('profit-neg',profit<0);}
async function loadRecipes(){try{const [inv,recs]=await Promise.all([api('/api/inventory'),api('/api/recipes')]);state.inventory=inv.items;const prevPid=$('recipeProduct').value;$('recipeProduct').innerHTML=state.products.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');if(prevPid&&state.products.some(p=>String(p.id)===String(prevPid)))$('recipeProduct').value=prevPid;$('recipesTable').innerHTML=recs.items.length?recs.items.map(r=>{const prod=state.products.find(p=>Number(p.id)===Number(r.product_id));const thumb=prod&&prod.image_url?`<img class="recipe-thumb" src="${esc(prod.image_url)}" alt="${esc(r.product_name)}" loading="lazy">`:'';const prof=Number(r.price)-Number(r.cost);return `<tr><td><div class="recipe-prod-cell">${thumb}<strong>${esc(r.product_name)}</strong></div></td><td>${money(r.price)}</td><td>${money(r.cost)}</td><td class="${prof>=0?'profit-pos':'profit-neg'}"><strong>${money(prof)}</strong></td><td>${r.lines.map(l=>`${esc(l.item_name)} (${l.qty} ${esc(l.unit)})`).join('، ')}</td><td><button class="small-action" data-edit-recipe="${r.product_id}">تعديل</button></td></tr>`;}).join(''):'<tr><td colspan="6" class="table-empty">لا توجد وصفات محفوظة بعد</td></tr>';document.querySelectorAll('[data-edit-recipe]').forEach(b=>b.onclick=async()=>{$('recipeProduct').value=b.dataset.editRecipe;$('recipeFormCard').classList.remove('hidden');await loadProductRecipe(Number(b.dataset.editRecipe));window.scrollTo({top:0,behavior:'smooth'});});if(state.products.length)await loadProductRecipe(Number($('recipeProduct').value));}catch(e){toast(e.message,'error');}}
async function loadProductRecipe(pid){try{const d=await api(`/api/recipes/${pid}`);$('recipeLines').innerHTML='';if(d.lines&&d.lines.length){d.lines.forEach(l=>{addRecipeLine(l.inventory_item_id,l.qty);});}else{addRecipeLine();}recalcRecipeSummary('init');const _cp=state.products.find(p=>Number(p.id)===Number(pid));loadRecipePhotoPicker(_cp?_cp.image_url:'');}catch(e){$('recipeLines').innerHTML='';addRecipeLine();recalcRecipeSummary('init');loadRecipePhotoPicker('');}}
function addRecipeLine(selectedId=null,qtyVal=''){const div=document.createElement('div');div.className='recipe-line';div.innerHTML=`<select>${state.inventory.map(i=>`<option value="${i.id}" ${Number(selectedId)===Number(i.id)?'selected':''}>${esc(i.name)} (${esc(i.unit)} · ${money(i.unit_cost)})</option>`).join('')}</select><input type="number" min="0.001" step="0.001" placeholder="الكمية" value="${qtyVal}"><button type="button">×</button>`;div.querySelector('select').onchange=()=>recalcRecipeSummary('lines');div.querySelector('input').oninput=()=>recalcRecipeSummary('lines');div.querySelector('button').onclick=()=>{div.remove();recalcRecipeSummary('lines');};$('recipeLines').appendChild(div);recalcRecipeSummary('lines');}
async function seedDefaultRecipes(){try{const d=await api('/api/recipes/seed-defaults',{method:'POST'});toast(`تم إنشاء ${d.created_recipes} وصفة و${d.created_ingredients} خامة جديدة (تخطي ${d.skipped_existing} موجودة مسبقاً)`);try{const b=await api('/api/bootstrap');state.products=b.products||state.products;}catch(_){}await loadRecipes();}catch(e){toast(e.message,'error');}}
async function saveRecipe(){const pid=Number($('recipeProduct').value);const lines=[...$('recipeLines').querySelectorAll('.recipe-line')].map(r=>({inventory_item_id:Number(r.querySelector('select').value),qty:Number(r.querySelector('input').value)}));const sale_price=Number($('recipeSellPriceInput').value);try{const res=await api('/api/recipes',{method:'POST',body:{product_id:pid,lines,sale_price,image_url:window._selectedRecipePhotoUrl||''}});const prod=state.products.find(p=>Number(p.id)===pid);if(prod){if(res.cost!==undefined)prod.cost=res.cost;if(res.price!==undefined&&res.price!==null)prod.price=res.price;if(window._selectedRecipePhotoUrl)prod.image_url=window._selectedRecipePhotoUrl;}if(typeof renderProducts==='function')renderProducts();$('recipeFormCard').classList.add('hidden');toast('تم حفظ الوصفة وتحديث سعر البيع');await loadRecipes();}catch(e){$('recipeFormError').textContent=e.message;}}

async function loadShifts(){try{const [d,summary,cm]=await Promise.all([api('/api/shifts'),api('/api/shifts/summary'),api('/api/cash-movements')]);$('cashMovementsTable').innerHTML=cm.items.length?cm.items.slice(0,50).map(x=>`<tr><td>${new Date(x.created_at).toLocaleString('ar-EG')}</td><td>${cashKindLabels[x.kind]||esc(x.kind)}</td><td>${money(x.amount)}</td><td>${esc(x.description)}</td><td>${esc(x.username)}</td></tr>`).join(''):'<tr><td colspan="5" class="table-empty">لا توجد حركات خزينة</td></tr>';$('shiftsTable').innerHTML=d.items.length?d.items.map(s=>`<tr><td>${s.id}</td><td>${esc(s.opened_by_name)}</td><td>${new Date(s.opened_at).toLocaleString('ar-EG')}</td><td>${s.closed_at?new Date(s.closed_at).toLocaleString('ar-EG'):'مفتوحة'}</td><td>${money(s.opening_cash)}</td><td>${s.closing_cash===null?'—':money(s.closing_cash)}</td><td>${s.difference===null?'—':money(s.difference)}</td></tr>`).join(''):'<tr><td colspan="7" class="table-empty">لا توجد ورديات</td></tr>';const s=state.openShift;$('shiftStatePill').textContent=s?`وردية مفتوحة رقم ${s.id}`:'لا توجد وردية مفتوحة';$('shiftStatePill').style.background=s?'#eaf5ef':'#fff0e3';$('shiftStatePill').style.color=s?'#34775e':'#be692f';$('shiftOpeningMetric').textContent=s?money(s.opening_cash):'—';$('shiftCashMetric').textContent=s?money(summary.cash_sales):'—';if($('shiftOtherMetric'))$('shiftOtherMetric').textContent=s?money(summary.other_sales):'—';$('shiftExpensesMetric').textContent=s?money(summary.expenses):'—';if($('shiftExpectedMetric'))$('shiftExpectedMetric').textContent=s?money(summary.expected_cash):'—';$('openShiftBtn').disabled=!!s;$('closeShiftBtn').disabled=!s;}catch(e){toast(e.message,'error');}}
function updateShiftUI(){$('completeOrderBtn').disabled=!state.cart.length||!state.openShift;}
async function openShift(){try{await api('/api/shifts/open',{method:'POST',body:{opening_cash:Number($('shiftCashInput').value||0)}});await refreshBootstrap();await loadShifts();$('shiftMessage').textContent='تم فتح الوردية';toast('تم فتح الوردية');}catch(e){$('shiftMessage').textContent=e.message;}}
async function closeShift(){if(!confirm('تأكيد إقفال الوردية؟'))return;try{const d=await api('/api/shifts/close',{method:'POST',body:{closing_cash:Number($('shiftCashInput').value),notes:$('shiftNotesInput').value}});toast(`تم إقفال الوردية. العجز/الزيادة: ${money(d.difference)}`);$('shiftMessage').textContent=`النقدية المتوقعة ${money(d.expected_cash)} — الفرق ${money(d.difference)}`;await refreshBootstrap();await loadShifts();}catch(e){$('shiftMessage').textContent=e.message;}}
async function saveCashMovement(){try{await api('/api/cash-movements',{method:'POST',body:{kind:$('cashMovementKind').value,amount:Number($('cashMovementAmount').value),description:$('cashMovementDescription').value.trim()}});$('cashMovementMessage').textContent='تم تسجيل الحركة';$('cashMovementAmount').value='';$('cashMovementDescription').value='';toast('تم تسجيل حركة الخزينة');await loadShifts();}catch(e){$('cashMovementMessage').textContent=e.message;}}

async function loadReport(){const day=$('reportDate').value||localTodayIso();try{const d=await api(`/api/reports/daily?date=${encodeURIComponent(day)}`);$('reportSales').textContent=money(d.totals.net);$('reportCost').textContent=money(d.cost_of_goods_sold);$('reportGross').textContent=money(d.gross_profit);$('reportExpenses').textContent=money(d.expenses);$('reportNet').textContent=money(d.net_profit);$('reportNote').textContent=`${d.note} عدد الطلبات: ${d.totals.order_count} · قبل الخصم: ${money(d.totals.gross)} · الخصومات: ${money(d.totals.discounts)} · التوصيل: ${money(d.totals.delivery_fees||0)} · المرتجعات: ${money(d.totals.returns_total||0)} · الملغاة: ${d.totals.cancelled_count||0} · قيمة المخزون: ${money(d.inventory_value||0)}`;$('paymentReportTable').innerHTML=d.by_payment.length?d.by_payment.map(x=>`<tr><td>${paymentLabels[x.payment_method]}</td><td>${x.count}</td><td>${money(x.total)}</td></tr>`).join(''):'<tr><td colspan="3" class="table-empty">لا توجد مبيعات</td></tr>';$('topItemsTable').innerHTML=d.top_items.length?d.top_items.map(x=>`<tr><td>${esc(x.name)}</td><td>${x.qty}</td><td>${money(x.total)}</td></tr>`).join(''):'<tr><td colspan="3" class="table-empty">لا توجد بيانات</td></tr>';state.lastReport=d;try{const al=await api('/api/audit-logs');$('auditLogsTable').innerHTML=al.items.length?al.items.slice(0,40).map(a=>`<tr><td>${new Date(a.created_at).toLocaleString('ar-EG')}</td><td>${esc(a.username||'—')}</td><td>${esc(a.action)}</td><td>${esc(a.entity)}</td><td>${esc(a.entity_id||'—')}</td></tr>`).join(''):'<tr><td colspan="5" class="table-empty">لا توجد سجلات</td></tr>';}catch(_){}}catch(e){toast(e.message,'error');}}
function exportReportCsv(){const d=state.lastReport;if(!d){toast('اعرض التقرير أولاً','error');return;}const rows=[['التاريخ',d.date],['عدد الطلبات',d.totals.order_count],['إجمالي قبل الخصم',d.totals.gross],['الخصومات',d.totals.discounts],['رسوم التوصيل',d.totals.delivery_fees||0],['المرتجعات',d.totals.returns_total||0],['صافي المبيعات',d.totals.net],['تكلفة البضاعة المباعة',d.cost_of_goods_sold],['مجمل الربح',d.gross_profit],['المصروفات',d.expenses],['صافي الربح التقديري',d.net_profit],['قيمة المخزون',d.inventory_value||0]];const csv='\uFEFF'+rows.map(r=>r.map(v=>`"${String(v).replace(/"/g,'""')}"`).join(',')).join('\n');const blob=new Blob([csv],{type:'text/csv;charset=utf-8;'});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=`grill_smart_report_${d.date}.csv`;a.click();URL.revokeObjectURL(a.href);toast('تم تصدير التقرير CSV');}
async function loadSettings(){const d=await api('/api/settings');const s=d.settings;state.settings=s;$('settingShopName').value=s.shop_name||'';$('settingShopPhone').value=s.shop_phone||'';$('settingShopAddress').value=s.shop_address||'';$('settingWhatsAppTemplate').value=s.whatsapp_template||'';$('settingCardSize').value=s.menu_card_size||'auto';$('settingShowImages').value=s.show_images||'1';$('settingReceiptWidth').value=s.receipt_width||'80';loadBackups();loadUsers();if(state.user?.role==='admin'){await loadUpdateStatus();}else{$('updatesCard').classList.add('hidden');}}
async function saveSettings(){const body={shop_name:$('settingShopName').value,shop_phone:$('settingShopPhone').value,shop_address:$('settingShopAddress').value,whatsapp_template:$('settingWhatsAppTemplate').value};try{await api('/api/settings',{method:'PUT',body});await refreshBootstrap();$('settingsMessage').textContent='تم حفظ بيانات المحل';toast('تم حفظ الإعدادات');}catch(e){$('settingsMessage').textContent=e.message;}}
async function saveDisplaySettings(){const body={menu_card_size:$('settingCardSize').value,show_images:$('settingShowImages').value,receipt_width:$('settingReceiptWidth').value};try{await api('/api/settings',{method:'PUT',body});await refreshBootstrap();renderProductGrid();toast('تم حفظ تفضيلات العرض');}catch(e){toast(e.message,'error');}}
async function createBackup(){try{const d=await api('/api/backup',{method:'POST',body:{}});$('backupMessage').textContent=`تم إنشاء النسخة ${d.file} (${d.size.toLocaleString()} بايت)`;toast('تم إنشاء النسخة الاحتياطية');loadBackups();}catch(e){$('backupMessage').textContent=e.message;}}
async function loadBackups(){try{const d=await api('/api/backups');$('backupList').innerHTML=d.items.length?d.items.map(x=>`<div class="backup-row"><span>${esc(x.name)} · ${(x.size/1024).toFixed(1)} KB</span><div style="display:flex;gap:6px"><button class="small-action" data-verify-backup="${esc(x.name)}">فحص</button><a href="/api/backups/${encodeURIComponent(x.name)}/download" class="small-action">تنزيل</a></div></div>`).join(''):'<small class="muted">لا توجد نسخ احتياطية بعد</small>';document.querySelectorAll('[data-verify-backup]').forEach(b=>b.onclick=async()=>{try{const v=await api(`/api/backups/${encodeURIComponent(b.dataset.verifyBackup)}/verify`);toast(v.ok?`النسخة سليمة (${v.orders_count} طلب)`:'النسخة بها خلل',v.ok?'success':'error');}catch(e){toast(e.message,'error');}});}catch(e){$('backupList').textContent=e.message;}}
async function loadUpdateStatus(){try{const d=await api('/api/update/status');$('currentAppVersion').textContent=d.current_version;$('updateManifestUrl').value=d.manifest_url||'';if(d.pending_update){$('updateMessage').textContent=`يوجد تحديث ${d.pending_update.version} جاهز. سيتم تثبيته تلقائيًا عند إعادة تشغيل السيرفر. ${d.pending_update.release_notes||''}`;}else{$('updateMessage').textContent=d.manifest_url?'فحص التحديثات يعمل تلقائيًا كل 6 ساعات.':'أضف رابط ملف تعريف التحديث مرة واحدة لتفعيل التحديث التلقائي.';}}catch(e){$('updateMessage').textContent=e.message;}}
async function saveUpdateSource(){try{const url=$('updateManifestUrl').value.trim();await api('/api/update/source',{method:'PUT',body:{manifest_url:url}});$('updateMessage').textContent=url?'تم حفظ مصدر التحديث. جارٍ إجراء الفحص الأول الآن، ثم سيفحص السيرفر تلقائيًا كل 6 ساعات.':'تم إيقاف فحص التحديثات التلقائي.';toast('تم حفظ مصدر التحديث');if(url)await checkForUpdates(true);}catch(e){$('updateMessage').textContent=e.message;toast(e.message,'error');}}
async function checkForUpdates(silent=false){try{const d=await api('/api/update/check',{method:'POST',body:{}});if(d.available){$('updateMessage').textContent=`يتوفر الإصدار ${d.latest_version} وتم تنزيله والتحقق منه. ${d.release_notes||''} سيتم تثبيته عند إعادة تشغيل السيرفر.`;if(!silent)toast(`تم تجهيز تحديث الإصدار ${d.latest_version}`);}else{$('updateMessage').textContent=`${d.message} — الإصدار الحالي ${d.current_version}`;if(!silent)toast(d.message);}}catch(e){if(!silent){$('updateMessage').textContent=e.message;toast(e.message,'error');}}}
function autoCheckUpdates(){try{const last=Number(localStorage.getItem('grillSmartLastUpdateCheck')||0);if(Date.now()-last<6*60*60*1000)return;localStorage.setItem('grillSmartLastUpdateCheck',String(Date.now()));checkForUpdates(true);}catch(e){/* updater still works manually if browser storage is disabled */}}

async function loadUsers(){if(state.user?.role!=='admin'){$('userManagementCard').classList.add('hidden');return;}try{const d=await api('/api/users');$('usersTable').innerHTML=d.items.map(u=>`<tr><td><strong>${esc(u.username)}</strong></td><td>${esc(u.role_label)}</td><td><span class="status-badge ${u.active?'status-ready':'status-cancelled'}">${u.active?'نشط':'موقوف'}</span></td><td>${u.id===state.user.id?'—':`<button class="small-action" data-toggle-user="${u.id}" data-active="${u.active?0:1}">${u.active?'إيقاف':'تفعيل'}</button>`}</td></tr>`).join('');document.querySelectorAll('[data-toggle-user]').forEach(b=>b.onclick=async()=>{try{await api(`/api/users/${b.dataset.toggleUser}/active`,{method:'PATCH',body:{active:b.dataset.active==='1'}});loadUsers();toast('تم تحديث حالة المستخدم');}catch(e){toast(e.message,'error');}});}catch(e){$('usersTable').innerHTML=`<tr><td colspan="4">${esc(e.message)}</td></tr>`;}}
async function createUser(){try{await api('/api/users',{method:'POST',body:{username:$('newUsername').value.trim(),password:$('newUserPassword').value,role:$('newUserRole').value}});$('newUsername').value='';$('newUserPassword').value='';$('userMessage').textContent='تم إنشاء المستخدم بنجاح';loadUsers();toast('تم إنشاء المستخدم');}catch(e){$('userMessage').textContent=e.message;}}
async function changePassword(){try{await api('/api/password',{method:'PUT',body:{old_password:$('oldPassword').value,new_password:$('newPassword').value}});$('oldPassword').value='';$('newPassword').value='';$('passwordMessage').textContent='تم تغيير كلمة المرور';toast('تم تغيير كلمة المرور');}catch(e){$('passwordMessage').textContent=e.message;}}

function bindEvents(){
  $('loginForm').addEventListener('submit',async e=>{e.preventDefault();$('loginError').textContent='';try{const d=await api('/api/login',{method:'POST',body:{username:$('loginUsername').value.trim(),password:$('loginPassword').value}});state.user=d.user;const b=await api('/api/bootstrap');applyBootstrap(b);showApp();navigate((rolePageAccess[state.user.role]||['pos'])[0]);await checkHealth();if(state.user.role==='admin')autoCheckUpdates();}catch(err){$('loginError').textContent=err.message;}});
  $('logoutBtn').onclick=async()=>{try{await api('/api/logout',{method:'POST',body:{}});}catch(e){}state.user=null;showLogin();};
  $('mainNav').querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>navigate(b.dataset.page));
  $('refreshBtn').onclick=async()=>{try{await refreshBootstrap();toast('تم تحديث البيانات');}catch(e){toast(e.message,'error');}};
  $('productSearch').addEventListener('input',renderProductGrid);const applyPosExpand=(on)=>{$('appShell').classList.toggle('pos-expanded',on);$('expandPosBtn').textContent=on?'🗗 تصغير الكاشير':'⛶ تكبير الكاشير';try{localStorage.setItem('grillSmartPosExpanded',on?'1':'0');}catch(_){}};$('expandPosBtn').onclick=()=>{const next=!$('appShell').classList.contains('pos-expanded');applyPosExpand(next);if(next){document.documentElement.requestFullscreen?.().catch(()=>{});}else if(document.fullscreenElement){document.exitFullscreen?.().catch(()=>{});}};try{if(localStorage.getItem('grillSmartPosExpanded')==='1')applyPosExpand(true);}catch(_){}$('sizeToggle').onclick=()=>{const sizes=['auto','large','medium','small'];state.cardSize=sizes[(sizes.indexOf(state.cardSize)+1)%sizes.length];$('sizeToggle').innerHTML=`حجم البطاقات: <b>${({auto:'تلقائي',large:'كبير',medium:'متوسط',small:'صغير'})[state.cardSize]}</b>`;renderProductGrid();};
  document.querySelectorAll('[data-type]').forEach(b=>b.onclick=()=>setOrderType(b.dataset.type));$('discountInput').oninput=renderCart;$('deliveryFeeInput').oninput=renderCart;$('completeOrderBtn').onclick=completeOrder;$('posWhatsAppBtn').onclick=()=>{if(state.cart.length){const items=state.cart.map(x=>`• ${x.name} × ${x.qty} = ${(x.qty*x.unit_price).toFixed(2)} ج.م`).join('\n');const t=cartTotals();const msg=`${state.settings.shop_name||'مشويات سمارت'}\nملخص الطلب:\n${items}\nالإجمالي: ${t.total.toFixed(2)} جنيه`;openWhatsAppChat($('customerPhone').value.trim(),msg);}else if(state.lastOrder){const url=waUrl(state.lastOrder);if(url)window.open(url,'_blank','noopener');else openWhatsAppChat('',`شكراً لاختيارك ${state.settings.shop_name||'مشويات سمارت'} ❤️`);}else{openWhatsAppChat($('customerPhone').value.trim(),`أهلاً بحضرتك في ${state.settings.shop_name||'مشويات سمارت'} ❤️`);}};$('clearCartBtn').onclick=()=>{if(state.cart.length&&confirm('تفريغ الطلب الحالي؟')){state.cart=[];renderCart();}};
  $('kitchenRefresh').onclick=()=>loadKitchen();$('ordersRefresh').onclick=loadOrders;$('ordersDate').value=localTodayIso();$('reportDate').value=localTodayIso();$('loadReportBtn').onclick=loadReport;
  $('showCustomerForm').onclick=()=>{$('customerFormCard').classList.toggle('hidden');};$('cancelCustomerBtn').onclick=()=>$('customerFormCard').classList.add('hidden');$('saveCustomerBtn').onclick=saveCustomer;$('customerSearch').addEventListener('input',debounce(loadCustomers,250));
  $('showProductForm').onclick=()=>{$('productFormCard').classList.remove('hidden');delete $('productFormCard').dataset.editId;};$('cancelProductBtn').onclick=()=>$('productFormCard').classList.add('hidden');$('saveProductBtn').onclick=saveProduct;$('manageProductSearch').addEventListener('input',renderManageProducts);$('showCategoryForm').onclick=()=>$('categoryFormCard').classList.toggle('hidden');$('cancelCategoryBtn').onclick=()=>$('categoryFormCard').classList.add('hidden');$('saveCategoryBtn').onclick=saveCategory;
  $('showInventoryForm').onclick=()=>$('inventoryFormCard').classList.toggle('hidden');$('cancelInventoryBtn').onclick=()=>$('inventoryFormCard').classList.add('hidden');$('saveInventoryBtn').onclick=saveInventory;$('showRecipeForm').onclick=()=>{$('recipeFormCard').classList.remove('hidden');$('recipeLines').innerHTML='';addRecipeLine();};$('closeRecipeForm').onclick=()=>$('recipeFormCard').classList.add('hidden');$('addRecipeLine').onclick=()=>addRecipeLine();$('recipeProduct').onchange=()=>loadProductRecipe(Number($('recipeProduct').value));$('saveRecipeBtn').onclick=saveRecipe;if($('recipeMarginInput'))$('recipeMarginInput').oninput=()=>recalcRecipeSummary('margin');if($('recipeSellPriceInput'))$('recipeSellPriceInput').oninput=()=>recalcRecipeSummary('price');document.querySelectorAll('[data-margin-preset]').forEach(b=>b.onclick=()=>{$('recipeMarginInput').value=b.dataset.marginPreset;recalcRecipeSummary('margin');});$('seedDefaultRecipesBtn').onclick=seedDefaultRecipes;$('showSupplierForm').onclick=()=>$('supplierFormCard').classList.toggle('hidden');$('cancelSupplierBtn').onclick=()=>$('supplierFormCard').classList.add('hidden');$('saveSupplierBtn').onclick=saveSupplier;$('refreshMovementsBtn').onclick=loadInventory;$('exportReportCsvBtn').onclick=exportReportCsv;
  $('openShiftBtn').onclick=openShift;$('closeShiftBtn').onclick=closeShift;$('saveCashMovementBtn').onclick=saveCashMovement;
  $('saveSettingsBtn').onclick=saveSettings;$('saveDisplaySettingsBtn').onclick=saveDisplaySettings;$('createBackupBtn').onclick=createBackup;$('createUserBtn').onclick=createUser;$('changePasswordBtn').onclick=changePassword;
  $('saveUpdateSourceBtn').onclick=saveUpdateSource;$('checkUpdateBtn').onclick=()=>checkForUpdates(false);
  $('modalBackdrop').addEventListener('click',e=>{if(e.target===$('modalBackdrop'))closeModal();});
  document.addEventListener('keydown',e=>{if(e.key==='Escape')closeModal();if(e.key==='/'&&$('appShell').classList.contains('hidden')===false&&!['INPUT','TEXTAREA'].includes(document.activeElement.tagName)){e.preventDefault();$('productSearch').focus();}if(e.key==='F1'){e.preventDefault();navigate('pos');}});
}
function debounce(fn,wait){let t;return(...args)=>{clearTimeout(t);t=setTimeout(()=>fn(...args),wait);};}

bindEvents();start();

// Smart POS customer search (phone / name / address) + notes + past orders picker + instant quick add
let _posCustTimer = null;
function _looksLikePhone(s){const d=(s||'').replace(/[^\d+]/g,'');return d.length>=5 && /^[\d+\s-]+$/.test((s||'').trim());}
function _looksLikeAddress(s){return /(شارع|ش\s|عمارة|برج|دور|شقة|ميدان|حي|منطقة|طريق|كورنيش|مساكن|تقسيم|بجوار|امام|أمام|بوابة|مدخل)/.test(s||'');}
function _addHistoryItemToCart(it){
  const pid=Number(it.product_id);
  const qty=Number(it.qty)||1;
  const prod=state.products.find(p=>Number(p.id)===pid) || state.products.find(p=>p.name===it.product_name);
  if(!prod){toast(`الصنف «${it.product_name}» غير متاح حالياً في القائمة`,'error');return;}
  const ex=state.cart.find(x=>Number(x.product_id)===Number(prod.id));
  if(ex){ex.qty=Number((Number(ex.qty)+qty).toFixed(3));}
  else{state.cart.push({product_id:prod.id,name:prod.name,price:Number(prod.price),qty:Number(qty.toFixed(3)),is_weighted:prod.is_weighted});}
  if(typeof renderCart==='function')renderCart();
  toast(`تمت إضافة ${qty} × ${prod.name} للفاتورة`);
}
async function loadPosCustomerHistory(custId, fallbackCust){
  const host=$('posCustomerHistory');
  if(!host)return;
  if(!custId){host.classList.add('hidden');host.innerHTML='';return;}
  host.classList.remove('hidden');
  host.innerHTML='<div style="font-size:10.5px;color:#64748b;text-align:center">جاري تحميل بيانات العميل وطلباته السابقة...</div>';
  try{
    const d=await api(`/api/customers/${custId}`);
    const cust=d.customer||fallbackCust||{};
    const addrs=d.addresses||[];
    const orders=(d.orders||[]).filter(o=>o.status!=='cancelled');
    let html='';
    // Addresses quick switcher
    const mainAddr=[cust.area,cust.address].filter(Boolean).join(' - ');
    const addrOptions=[];
    if(mainAddr)addrOptions.push({label:'الرئيسي',full:mainAddr});
    addrs.forEach(a=>{const full=[a.area,a.address].filter(Boolean).join(' - ');if(full&&!addrOptions.some(x=>x.full===full))addrOptions.push({label:a.label||'عنوان',full});});
    if(addrOptions.length){
      html+=`<div class="smart-hist-addr-row"><span style="font-size:10px;color:#64748b;font-weight:700">📍 العنوان:</span>${addrOptions.map((a,i)=>`<button type="button" class="smart-hist-addr-chip ${i===0?'active':''}" data-pick-addr="${esc(a.full)}">${esc(a.label)}: ${esc(a.full)}</button>`).join('')}</div>`;
    }
    // Customer notes
    if(cust.notes && cust.notes.trim()){
      html+=`<div class="smart-hist-note"><span>📝 ${esc(cust.notes)}</span><button type="button" data-copy-cust-note="1">نسخ للمطبخ</button></div>`;
    }
    // Past orders
    html+=`<div class="smart-hist-title"><span>🧾 الطلبات السابقة (${orders.length})</span><small style="font-weight:600;color:#64748b">اضغط على أي صنف أو إعادة الطلب</small></div>`;
    if(!orders.length){
      html+='<div style="font-size:10px;color:#94a3b8;text-align:center;padding:4px 0">لا توجد طلبات سابقة مسجلة لهذا العميل</div>';
    }else{
      html+=orders.slice(0,5).map((o,oi)=>{
        const dt=o.order_date||(o.created_at?String(o.created_at).slice(0,10):'');
        const its=o.items||[];
        return `<div class="smart-hist-order">
          <div class="smart-hist-order-head">
            <span>#${esc(o.order_no||o.id)} <small>${esc(dt)} · ${money(o.total)}</small></span>
            ${its.length?`<button type="button" class="smart-hist-reorder" data-reorder-idx="${oi}">↻ إعادة الطلب</button>`:''}
          </div>
          ${its.length?`<div class="smart-hist-items">${its.map((it,ii)=>`<button type="button" class="smart-hist-item-chip" data-add-prev-item="${oi}:${ii}">＋ ${it.qty}× ${esc(it.product_name)}</button>`).join('')}</div>`:`<div style="font-size:9.5px;color:#94a3b8">بدون تفاصيل أصناف</div>`}
        </div>`;
      }).join('');
    }
    host.innerHTML=html;
    host.querySelectorAll('[data-pick-addr]').forEach(btn=>btn.onclick=()=>{
      $('customerAddress').value=btn.dataset.pickAddr;
      $('customerAddress').classList.remove('hidden');
      host.querySelectorAll('[data-pick-addr]').forEach(x=>x.classList.remove('active'));
      btn.classList.add('active');
      toast('تم تحديد العنوان للفاتورة');
    });
    const noteBtn=host.querySelector('[data-copy-cust-note]');
    if(noteBtn)noteBtn.onclick=()=>{const cur=$('orderNotes').value.trim();$('orderNotes').value=cur?`${cur} | ${cust.notes}`:cust.notes;toast('تم نسخ ملاحظة العميل لملاحظات المطبخ');};
    host.querySelectorAll('[data-reorder-idx]').forEach(btn=>btn.onclick=()=>{
      const ord=orders[Number(btn.dataset.reorderIdx)];
      if(!ord||!ord.items)return;
      ord.items.forEach(it=>_addHistoryItemToCart(it));
    });
    host.querySelectorAll('[data-add-prev-item]').forEach(btn=>btn.onclick=()=>{
      const [oi,ii]=btn.dataset.addPrevItem.split(':').map(Number);
      const ord=orders[oi];
      if(ord&&ord.items&&ord.items[ii])_addHistoryItemToCart(ord.items[ii]);
    });
  }catch(e){
    host.innerHTML=`<div style="font-size:10px;color:#b91c1c">تعذر تحميل الطلبات السابقة</div>`;
  }
}
function selectPosCustomer(c, isNew=false){
  if(!c)return;
  $('customerName').value=c.name||'';
  $('customerPhone').value=c.phone||'';
  const addr=[c.area,c.address].filter(Boolean).join(' - ');
  if(addr)$('customerAddress').value=addr;
  if(state.orderType==='delivery' || addr)$('customerAddress').classList.remove('hidden');
  const badge=$('posCustomerBadge');
  if(badge){badge.classList.remove('hidden');badge.innerHTML=`<span>✓ ${isNew?'عميل جديد محفوظ':'عميل مسجل'}: ${esc(c.name||c.phone)}${c.phone?` (${esc(c.phone)})`:''}</span><button type="button" class="smart-cust-clear" title="مسح">×</button>`;const cb=badge.querySelector('.smart-cust-clear');if(cb)cb.onclick=()=>{badge.classList.add('hidden');$('posCustomerHistory').classList.add('hidden');$('posCustomerHistory').innerHTML='';$('customerName').value='';$('customerPhone').value='';$('customerAddress').value='';$('posCustomerSearch').value='';};}
  $('posCustomerResults').classList.add('hidden');
  $('posQuickAddBox').classList.add('hidden');
  $('posCustomerSearch').value='';
  if(!isNew && c.id)loadPosCustomerHistory(c.id,c);
  else if($('posCustomerHistory')){$('posCustomerHistory').classList.add('hidden');$('posCustomerHistory').innerHTML='';}
}
function openPosQuickAdd(rawQuery=''){
  const q=(rawQuery||'').trim();
  const box=$('posQuickAddBox');
  if(!box)return;
  $('posCustomerResults').classList.add('hidden');
  box.classList.remove('hidden');
  $('qaCustName').value='';$('qaCustPhone').value='';$('qaCustAddress').value='';
  if(_looksLikePhone(q)){$('qaCustPhone').value=q.replace(/\s+/g,'');$('qaCustName').focus();}
  else if(_looksLikeAddress(q)){$('qaCustAddress').value=q;$('qaCustName').focus();}
  else if(q){$('qaCustName').value=q;$('qaCustPhone').focus();}
  else{$('qaCustPhone').focus();}
}
async function savePosQuickCustomer(){
  const name=$('qaCustName').value.trim();
  const phone=$('qaCustPhone').value.trim();
  const address=$('qaCustAddress').value.trim();
  if(!name){toast('اكتب اسم العميل','error');$('qaCustName').focus();return;}
  if(!phone){toast('اكتب رقم موبايل العميل','error');$('qaCustPhone').focus();return;}
  try{
    const res=await api('/api/customers',{method:'POST',body:{name,phone,address}});
    selectPosCustomer({id:res.id,name,phone,address},true);
    toast('تم حفظ العميل وتحديده للفاتورة');
  }catch(e){
    if(String(e.message||'').includes('مسجل')||String(e.message||'').includes('موجود')){
      try{
        const f=await api(`/api/customers?q=${encodeURIComponent(phone)}`);
        if(f.items&&f.items.length){selectPosCustomer(f.items[0],false);toast('العميل مسجل بالفعل وتم تحديده');return;}
      }catch(_){}
    }
    toast(e.message,'error');
  }
}
async function runPosCustomerSearch(q){
  const box=$('posCustomerResults');
  if(!box)return;
  const term=(q||'').trim();
  if(!term){box.classList.add('hidden');return;}
  try{
    const d=await api(`/api/customers?q=${encodeURIComponent(term)}`);
    const items=d.items||[];
    let html=items.slice(0,8).map((c,idx)=>{
      const mainAddr=[c.area,c.address].filter(Boolean).join(' - ');
      const extraCount=(c.addresses||[]).filter(a=>[a.area,a.address].filter(Boolean).join(' - ')!==mainAddr).length;
      const addrLine=mainAddr?`📍 ${esc(mainAddr)}${extraCount>0?` (+${extraCount} عنوان)`:''}`:'📍 بدون عنوان مسجل';
      const noteLine=(c.notes&&c.notes.trim())?`<span class="smart-cust-note-pill">📝 ${esc(c.notes)}</span>`:'';
      return `<button type="button" class="smart-cust-item" data-pick-cust="${idx}"><strong><span>${esc(c.name)}</span><span class="smart-cust-count">${Number(c.orders_count||0)} طلب</span></strong><small>📞 ${esc(c.phone||'—')}</small><span class="smart-cust-addr">${addrLine}</span>${noteLine}</button>`;
    }).join('');
    if(!items.length)html=`<div style="padding:8px 10px;font-size:11px;color:#64748b;text-align:center">لا يوجد عميل مطابق لـ «${esc(term)}»</div>`;
    html+=`<button type="button" class="smart-cust-add-opt" data-add-new-cust="1">＋ إضافة عميل جديد: «${esc(term)}»</button>`;
    box.innerHTML=html;
    box.classList.remove('hidden');
    box.querySelectorAll('[data-pick-cust]').forEach(btn=>btn.onclick=()=>selectPosCustomer(items[Number(btn.dataset.pickCust)],false));
    const addBtn=box.querySelector('[data-add-new-cust]');
    if(addBtn)addBtn.onclick=()=>openPosQuickAdd(term);
  }catch(e){box.classList.add('hidden');}
}
function initSmartPosCustomer(){
  const inp=$('posCustomerSearch');
  if(!inp || inp.dataset.smartReady)return;
  inp.dataset.smartReady='1';
  inp.addEventListener('input',()=>{clearTimeout(_posCustTimer);_posCustTimer=setTimeout(()=>runPosCustomerSearch(inp.value),150);});
  inp.addEventListener('focus',()=>{if(inp.value.trim())runPosCustomerSearch(inp.value);});
  const saveBtn=$('posQuickAddSave'),closeBtn=$('posQuickAddClose');
  if(saveBtn)saveBtn.onclick=savePosQuickCustomer;
  if(closeBtn)closeBtn.onclick=()=>$('posQuickAddBox').classList.add('hidden');
  ['qaCustName','qaCustPhone','qaCustAddress'].forEach(id=>{const el=$(id);if(el)el.addEventListener('keydown',ev=>{if(ev.key==='Enter'){ev.preventDefault();savePosQuickCustomer();}});});
  document.addEventListener('click',ev=>{const w=inp.closest('.smart-cust-wrap');if(w&&!w.contains(ev.target))$('posCustomerResults').classList.add('hidden');});
}
initSmartPosCustomer();

// v15: Collapsible slim sidebar, full-height Cashier mode, animated offers ticker, 12-photo picker, Smart Offers & Cost Alerts page
window._selectedRecipePhotoUrl = '';
window._menuPhotos = [];

async function loadRecipePhotoPicker(currentUrl=''){
  const host=$('recipePhotoPicker');
  if(!host)return;
  if(!window._menuPhotos.length){
    try{const d=await api('/api/menu-photos');window._menuPhotos=d.items||[];}catch(_){window._menuPhotos=[];}
  }
  window._selectedRecipePhotoUrl = currentUrl || '';
  const lbl=$('recipeSelectedPhotoName');
  const match=window._menuPhotos.find(x=>x.url===window._selectedRecipePhotoUrl);
  if(lbl)lbl.textContent=match?`المختارة: ${match.label}`:'اختر صورة بالضغط عليها';
  host.innerHTML=window._menuPhotos.map((ph,i)=>`<button type="button" class="photo-pick-btn ${ph.url===window._selectedRecipePhotoUrl?'selected':''}" data-pick-photo="${i}"><img src="${esc(ph.url)}" alt="${esc(ph.label)}" loading="lazy"><span>${esc(ph.label)}</span></button>`).join('') || '<small class="muted">لا توجد صور محفوظة بعد</small>';
  host.querySelectorAll('[data-pick-photo]').forEach(btn=>btn.onclick=()=>{
    const ph=window._menuPhotos[Number(btn.dataset.pickPhoto)];
    if(!ph)return;
    window._selectedRecipePhotoUrl=ph.url;
    host.querySelectorAll('.photo-pick-btn').forEach(x=>x.classList.remove('selected'));
    btn.classList.add('selected');
    if(lbl)lbl.textContent=`المختارة: ${ph.label}`;
    toast(`تم اختيار صورة: ${ph.label}`);
  });
}

function updateOffersTicker(){ /* removed in v17: offers animate inside menu cards */ }

async function runCostSimulator(){
  const ingId=Number($('simIngSelect')?.value||0);
  const newCost=Number($('simNewCostInput')?.value||0);
  const box=$('simResultsBox');
  if(!box)return;
  if(!ingId||newCost<=0){box.innerHTML='<small class="muted">اختر الخامة واكتب سعر الشراء الجديد ثم اضغط احسب.</small>';return;}
  try{
    const [invRes,recRes]=await Promise.all([api('/api/inventory'),api('/api/recipes')]);
    const inv=(invRes.items||[]).find(x=>Number(x.id)===ingId);
    if(!inv){box.innerHTML='<small class="muted">الخامة غير موجودة.</small>';return;}
    const oldCost=Number(inv.unit_cost||0);
    const diff=Number((newCost-oldCost).toFixed(2));
    const chgPct=oldCost>0?Number(((diff/oldCost)*100).toFixed(1)):0;
    const affected=(recRes.items||[]).filter(r=>(r.lines||[]).some(l=>Number(l.inventory_item_id)===ingId));
    if(!affected.length){box.innerHTML=`<div class="smart-offer-card"><small>لا توجد أصناف مرتبطة بوصفة تستخدم «${esc(inv.name)}» حالياً.</small></div>`;return;}
    box.innerHTML=`<div style="font-size:11.5px;font-weight:800;color:${diff>=0?'#c2410c':'#15803d'}">${esc(inv.name)}: من ${money(oldCost)} إلى ${money(newCost)} (${diff>=0?'+':''}${chgPct}%) — الأصناف المتأثرة: ${affected.length}</div>`+
      affected.map(r=>{
        const ln=(r.lines||[]).find(l=>Number(l.inventory_item_id)===ingId);
        const costDelta=Number((diff*Number(ln.qty)).toFixed(2));
        const curPrice=Number(r.price||0);
        const sugPrice=diff>0?Number((curPrice+costDelta*1.25).toFixed(2)):curPrice;
        const sugPct=curPrice>0?Number((((sugPrice-curPrice)/curPrice)*100).toFixed(1)):0;
        const prod=state.products.find(p=>Number(p.id)===Number(r.product_id));
        const img=prod&&prod.image_url?`<img src="${esc(prod.image_url)}" alt="">`:'';
        return `<div class="smart-prod-line"><div class="smart-prod-info">${img}<div><strong>${esc(r.product_name)}</strong><br><small>الحالي: ${money(curPrice)} · فرق التكلفة: ${costDelta>=0?'+':''}${money(costDelta)} · المقترح: <b style="color:#c2410c">${money(sugPrice)} (+${sugPct}%)</b></small></div></div><div class="smart-prod-actions"><input class="smart-pct-input" type="number" step="0.5" value="${sugPct}" data-sim-pct="${r.product_id}" title="نسبة الرفع %"><button type="button" class="btn btn-primary" style="padding:5px 9px;font-size:10.5px" data-sim-apply="${r.product_id}" data-cur-price="${curPrice}">تطبيق الرفع</button></div></div>`;
      }).join('');
    box.querySelectorAll('[data-sim-apply]').forEach(btn=>btn.onclick=async()=>{
      const pid=Number(btn.dataset.simApply);
      const curP=Number(btn.dataset.curPrice);
      const pct=Number(box.querySelector(`[data-sim-pct="${pid}"]`).value)||0;
      const np=Number((curP*(1+pct/100)).toFixed(2));
      try{
        await api('/api/smart-offers/apply',{method:'POST',body:{product_id:pid,new_price:np,mark_offer:0}});
        const p=state.products.find(x=>Number(x.id)===pid);if(p)p.price=np;
        if(typeof renderProducts==='function')renderProducts();
        updateOffersTicker();
        toast(`تم رفع سعر الصنف إلى ${money(np)} (+${pct}%)`);
        runCostSimulator();
      }catch(e){toast(e.message,'error');}
    });
  }catch(e){toast(e.message,'error');}
}

async function loadSmartOffers(){
  try{
    const [d,invRes]=await Promise.all([api('/api/smart-offers'),api('/api/inventory')]);
    state.inventory=invRes.items||state.inventory;
    // Populate simulator select
    const simSel=$('simIngSelect');
    if(simSel){
      const prev=simSel.value;
      simSel.innerHTML=state.inventory.map(i=>`<option value="${i.id}">${esc(i.name)} (${money(i.unit_cost)} / ${esc(i.unit)})</option>`).join('');
      if(prev)simSel.value=prev;
    }
    // 1. Price alerts
    const aHost=$('smartPriceAlerts');
    const alerts=d.alerts||[];
    if(aHost){
      aHost.innerHTML=alerts.length?alerts.map(al=>`<div class="smart-offer-card alert-up">
        <div class="smart-offer-head"><strong>📈 ${esc(al.item_name)}</strong><span class="smart-badge-up">${al.change_pct>=0?'+':''}${al.change_pct}%</span></div>
        <small>تغيّر سعر الشراء من ${money(al.old_cost)} إلى <b>${money(al.new_cost)}</b> لكل ${esc(al.unit)}</small>
        ${(al.affected_products||[]).map(p=>`<div class="smart-prod-line"><div class="smart-prod-info"><div><strong>${esc(p.product_name)}</strong><br><small>السعر الحالي: ${money(p.old_price)} → المقترح: <b style="color:#c2410c">${money(p.suggested_price)} (+${p.suggested_increase_pct}%)</b></small></div></div><div class="smart-prod-actions"><input class="smart-pct-input" type="number" step="0.5" value="${p.suggested_increase_pct}" data-alert-pct="${p.product_id}"><button type="button" class="btn btn-primary" style="padding:4px 8px;font-size:10px" data-alert-apply="${p.product_id}" data-old-price="${p.old_price}">رفع السعر</button></div></div>`).join('')}
        <button type="button" class="btn btn-soft" style="padding:5px 8px;font-size:10px" data-dismiss-alert="${al.id}">إغلاق التنبيه</button>
      </div>`).join(''):'<div class="table-empty">لا توجد تنبيهات تغيّر سعر شراء معلّقة — جرّب المحاكي السريع بالأسفل أو اشتري خامة بسعر مختلف</div>';
      aHost.querySelectorAll('[data-alert-apply]').forEach(btn=>btn.onclick=async()=>{
        const pid=Number(btn.dataset.alertApply),oldP=Number(btn.dataset.oldPrice);
        const pct=Number(aHost.querySelector(`[data-alert-pct="${pid}"]`).value)||0;
        const np=Number((oldP*(1+pct/100)).toFixed(2));
        try{await api('/api/smart-offers/apply',{method:'POST',body:{product_id:pid,new_price:np}});const p=state.products.find(x=>Number(x.id)===pid);if(p)p.price=np;if(typeof renderProducts==='function')renderProducts();updateOffersTicker();toast(`تم رفع السعر إلى ${money(np)}`);loadSmartOffers();}catch(e){toast(e.message,'error');}
      });
      aHost.querySelectorAll('[data-dismiss-alert]').forEach(btn=>btn.onclick=async()=>{try{await api(`/api/smart-offers/alerts/${btn.dataset.dismissAlert}/dismiss`,{method:'POST'});loadSmartOffers();}catch(e){toast(e.message,'error');}});
    }
    // 2. Overstock & near-expiry suggestions
    const sHost=$('smartOfferSuggestions');
    const sugs=d.suggestions||[];
    if(sHost){
      sHost.innerHTML=sugs.length?sugs.map(sg=>`<div class="smart-offer-card ${sg.severity==='urgent'?'urgent':'overstock'}">
        <div class="smart-offer-head"><strong>${esc(sg.item_name)}</strong><span class="${sg.severity==='urgent'?'smart-badge-urgent':'smart-badge-over'}">${esc(sg.reason)}</span></div>
        <small>الرصيد: <b>${sg.stock} ${esc(sg.unit)}</b> (الحد الأدنى: ${sg.min_stock})${sg.expiry_date?` · الصلاحية: ${esc(sg.expiry_date)}`:''}</small>
        ${(sg.products||[]).map(p=>`<div class="smart-prod-line"><div class="smart-prod-info">${p.image_url?`<img src="${esc(p.image_url)}" alt="">`:''}<div><strong>${esc(p.product_name)}</strong><br><small>الحالي: ${money(p.price)} → بعد خصم <b>${p.suggested_discount_pct}%</b>: <b style="color:#15803d">${money(p.suggested_price)}</b> (ربح: ${money(p.profit_after)})</small></div></div><div class="smart-prod-actions"><input class="smart-pct-input" type="number" step="1" min="1" max="60" value="${p.suggested_discount_pct}" data-disc-pct="${p.product_id}"><button type="button" class="btn btn-primary" style="padding:4px 8px;font-size:10px" data-disc-apply="${p.product_id}" data-orig-price="${p.price}">تطبيق عرض</button></div></div>`).join('')}
      </div>`).join(''):'<div class="table-empty">المخزون متوازن حالياً — لا توجد رواقد مرتفعة أو خامات قريبة الانتهاء</div>';
      sHost.querySelectorAll('[data-disc-apply]').forEach(btn=>btn.onclick=async()=>{
        const pid=Number(btn.dataset.discApply),origP=Number(btn.dataset.origPrice);
        const pct=Number(sHost.querySelector(`[data-disc-pct="${pid}"]`).value)||0;
        const np=Number((origP*(1-pct/100)).toFixed(2));
        try{await api('/api/smart-offers/apply',{method:'POST',body:{product_id:pid,new_price:np,mark_offer:1}});const p=state.products.find(x=>Number(x.id)===pid);if(p){p.price=np;p.is_offer=1;}if(typeof renderProducts==='function')renderProducts();updateOffersTicker();toast(`تم تفعيل عرض خصم ${pct}% بسعر ${money(np)}`);loadSmartOffers();}catch(e){toast(e.message,'error');}
      });
    }
    updateOffersTicker();
  }catch(e){toast(e.message,'error');}
}

function initV15SmartUI(){
  const shell=document.querySelector('.app-shell');
  if(shell && localStorage.getItem('gs_sidebar_collapsed')==='1')shell.classList.add('sidebar-collapsed');
  if(shell && document.querySelector('#page-pos.active-page'))shell.classList.add('on-pos');
  const tBtn=$('toggleSidebarBtn');
  if(tBtn && !tBtn.dataset.ready){
    tBtn.dataset.ready='1';
    tBtn.onclick=()=>{
      shell.classList.toggle('sidebar-collapsed');
      localStorage.setItem('gs_sidebar_collapsed', shell.classList.contains('sidebar-collapsed')?'1':'0');
    };
  }

  const rBtn=$('refreshSmartOffersBtn');
  if(rBtn && !rBtn.dataset.ready){rBtn.dataset.ready='1';rBtn.onclick=loadSmartOffers;}
  const sBtn=$('runCostSimBtn');
  if(sBtn && !sBtn.dataset.ready){sBtn.dataset.ready='1';sBtn.onclick=runCostSimulator;}
  updateOffersTicker();
}
initV15SmartUI();


function openDatesModal(item){
  const body=`<div class="form-grid" style="grid-template-columns:1fr 1fr">
    <label>تاريخ الإنتاج<input data-m-prod="1" type="date" value="${esc(item.production_date||'')}"></label>
    <label>تاريخ الانتهاء<input data-m-exp="1" type="date" value="${esc(item.expiry_date||'')}"></label>
  </div>
  <div class="form-footer"><button type="button" class="btn btn-primary" data-save-dates="1">حفظ التواريخ</button><button type="button" class="btn btn-soft" onclick="closeModal()">إلغاء</button></div>`;
  openModal(`تواريخ الإنتاج والانتهاء: ${item.name}`, body);
  const sbtn=document.querySelector('[data-save-dates]');
  if(sbtn)sbtn.onclick=async()=>{
    const production_date=(document.querySelector('[data-m-prod]')?.value||'')||'';
    const expiry_date=(document.querySelector('[data-m-exp]')?.value||'')||'';
    try{
      await api(`/api/inventory/${item.id}/dates`,{method:'PUT',body:{production_date,expiry_date}});
      closeModal();toast('تم تحديث تواريخ الإنتاج والانتهاء');await loadInventory();
    }catch(e){toast(e.message,'error');}
  };
}

// v17: Universal table header sort & filter + standalone Stagnant/Expiry Stock Alerts page
let _stockAlertFilter = 'all';

function _parseSortVal(text){
  const clean=(text||'').replace(/[^\d.\-]/g,'');
  if(/^\d{4}-\d{2}-\d{2}/.test((text||'').trim())) return {type:'date', val:new Date((text||'').trim().slice(0,10)).getTime()||0};
  const num=parseFloat(clean);
  if(clean!=='' && !Number.isNaN(num) && /^[\s\d.,+\-−ج.م%×]+$/.test((text||'').replace(/يوم/g,''))) return {type:'num', val:num};
  return {type:'str', val:(text||'').trim()};
}

function initUniversalTableSortAndFilter(){
  document.querySelectorAll('.table-card table').forEach(table=>{
    const thead=table.querySelector('thead');
    const tbody=table.querySelector('tbody');
    if(!thead||!tbody||table.dataset.sortReady)return;
    table.dataset.sortReady='1';
    // Inject compact filter input right above the table inside .table-card
    const card=table.closest('.table-card');
    if(card && !card.querySelector('.table-filter-bar')){
      const bar=document.createElement('div');
      bar.className='table-filter-bar';
      bar.innerHTML='<input type="search" placeholder="🔎 ابحث أو صفِّ داخل الجدول..." data-tbl-filter="1"><small data-tbl-count="1"></small>';
      card.insertBefore(bar, table);
      const inp=bar.querySelector('[data-tbl-filter]');
      const cnt=bar.querySelector('[data-tbl-count]');
      inp.addEventListener('input',()=>{
        const q=inp.value.trim().toLowerCase();
        let vis=0;
        tbody.querySelectorAll('tr').forEach(tr=>{
          if(tr.querySelector('.table-empty'))return;
          const ok=!q || tr.innerText.toLowerCase().includes(q);
          tr.style.display=ok?'':'none';
          if(ok)vis++;
        });
        if(cnt)cnt.textContent=q?`المعروض: ${vis}`:'';
      });
    }
    // Clickable sortable headers
    const ths=[...thead.querySelectorAll('th')];
    ths.forEach((th,colIdx)=>{
      if(!th.textContent.trim())return;
      th.classList.add('sortable-th');
      th.title='اضغط للترتيب تصاعدي / تنازلي';
      th.onclick=()=>{
        const asc=!th.classList.contains('sort-asc');
        ths.forEach(x=>x.classList.remove('sort-asc','sort-desc'));
        th.classList.add(asc?'sort-asc':'sort-desc');
        const rows=[...tbody.querySelectorAll('tr')].filter(r=>!r.querySelector('.table-empty'));
        rows.sort((a,b)=>{
          const ta=a.children[colIdx]?.innerText||'';
          const tb=b.children[colIdx]?.innerText||'';
          const va=_parseSortVal(ta), vb=_parseSortVal(tb);
          let cmp=0;
          if(va.type==='num'&&vb.type==='num') cmp=va.val-vb.val;
          else if(va.type==='date'&&vb.type==='date') cmp=va.val-vb.val;
          else cmp=String(va.val).localeCompare(String(vb.val),'ar');
          return asc?cmp:-cmp;
        });
        rows.forEach(r=>tbody.appendChild(r));
      };
    });
  });
}

async function loadStockAlerts(){
  try{
    const d=await api('/api/inventory');
    const items=d.items||[];
    state.inventory=items;
    const today=new Date();today.setHours(0,0,0,0);
    const rows=[];
    let expCnt=0,soonCnt=0,stagCnt=0,riskVal=0;
    items.forEach(it=>{
      const stock=Number(it.stock||0),minS=Number(it.min_stock||0),uc=Number(it.unit_cost||0);
      const val=Number((stock*uc).toFixed(2));
      let days=null;
      if(it.expiry_date){
        const dt=new Date(it.expiry_date+'T00:00:00');
        days=Math.round((dt-today)/86400000);
      }
      const isExpired=days!==null && days<0;
      const isSoon=days!==null && days>=0 && days<=7;
      const isStagnant=minS>0 && stock>=minS*1.8;
      if(isExpired)expCnt++;
      if(isSoon)soonCnt++;
      if(isStagnant)stagCnt++;
      if(isExpired||isSoon||isStagnant){
        riskVal+=val;
        const cat=isExpired?'expired':(isSoon?'soon':'stagnant');
        const label=isExpired?'🔴 منتهية الصلاحية':(isSoon?'🟡 قريبة الانتهاء':`🟠 راقد (${(stock/minS).toFixed(1)}×)`);
        const badgeCls=isExpired?'status-cancelled':(isSoon?'status-preparing':'status-new');
        rows.push({it,stock,val,days,cat,label,badgeCls});
      }
    });
    if($('kpiExpiredCount'))$('kpiExpiredCount').textContent=expCnt;
    if($('kpiSoonCount'))$('kpiSoonCount').textContent=soonCnt;
    if($('kpiStagnantCount'))$('kpiStagnantCount').textContent=stagCnt;
    if($('kpiAtRiskValue'))$('kpiAtRiskValue').textContent=money(riskVal);
    const filtered=rows.filter(r=>_stockAlertFilter==='all'||r.cat===_stockAlertFilter);
    const tbody=$('stockAlertsTable');
    if(!tbody)return;
    tbody.innerHTML=filtered.length?filtered.map(r=>`<tr>
      <td><strong>${esc(r.it.name)}</strong></td>
      <td><span class="status-badge ${r.badgeCls}">${esc(r.label)}</span></td>
      <td>${r.stock} ${esc(r.it.unit)}</td>
      <td>${money(r.val)}</td>
      <td>${esc(r.it.production_date||'—')}</td>
      <td>${esc(r.it.expiry_date||'—')}</td>
      <td>${r.days===null?'—':(r.days<0?`${r.days} يوم (منتهية)`:`${r.days} يوم`)}</td>
      <td style="display:flex;gap:4px">
        <button type="button" class="small-action" data-sa-dates="${r.it.id}">تواريخ</button>
        <button type="button" class="small-action" style="background:#fff0e3;color:#c2410c" data-sa-offer="1">عرض ذكي</button>
      </td>
    </tr>`).join(''):'<tr><td colspan="8" class="table-empty">لا توجد خامات ضمن هذا التصنيف حالياً</td></tr>';
    tbody.querySelectorAll('[data-sa-dates]').forEach(b=>b.onclick=()=>{const item=items.find(x=>Number(x.id)===Number(b.dataset.saDates));if(item)openDatesModal(item);});
    tbody.querySelectorAll('[data-sa-offer]').forEach(b=>b.onclick=()=>{const nav=document.querySelector('[data-page="smart-offers"]');if(nav)nav.click();});
    initUniversalTableSortAndFilter();
  }catch(e){toast(e.message,'error');}
}

function initV17UI(){
  initUniversalTableSortAndFilter();
  const rBtn=$('refreshStockAlertsBtn');
  if(rBtn && !rBtn.dataset.ready){rBtn.dataset.ready='1';rBtn.onclick=loadStockAlerts;}
  const tabs=$('stockAlertTabs');
  if(tabs && !tabs.dataset.ready){
    tabs.dataset.ready='1';
    tabs.querySelectorAll('[data-sa-filter]').forEach(btn=>btn.onclick=()=>{
      _stockAlertFilter=btn.dataset.saFilter;
      tabs.querySelectorAll('[data-sa-filter]').forEach(x=>x.classList.remove('active'));
      btn.classList.add('active');
      loadStockAlerts();
    });
  }
}
initV17UI();

