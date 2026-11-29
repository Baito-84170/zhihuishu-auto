// 测试夹具：在页面里造一个 Element Plus 结构的测验弹窗，用于端到端验证脚本识别与作答
// 通过 base64 + TextDecoder 注入，避免命令行多行字符串问题
(function buildMockQuiz() {
  var old = document.querySelector('#mock-quiz');
  if (old) old.remove();

  var QS = [
    { t: '（单选题）总体国家安全观的核心是', o: ['人民安全', '政治安全', '经济安全', '军事安全'], multi: false },
    { t: '（多选题）总体国家安全观涵盖的领域包括', o: ['政治安全', '军事安全', '经济安全', '文化安全'], multi: true },
    { t: '（判断题）国家安全只包括军事安全', o: ['正确', '错误'], multi: false }
  ];

  var wrap = document.createElement('div');
  wrap.id = 'mock-quiz';
  wrap.className = 'el-dialog';
  wrap.style.cssText = 'position:fixed;top:70px;left:70px;width:600px;background:#fff;z-index:2147483000;' +
    'padding:16px;border:2px solid #0ea5e9;border-radius:8px;box-shadow:0 0 24px rgba(0,0,0,.35)';

  var html = '<div class="el-dialog__body"><div style="font-weight:700;margin-bottom:10px">[测试夹具] 章节测试</div>';
  QS.forEach(function (q, qi) {
    html += '<div class="question-item" data-qi="' + qi + '">';
    html += '<div class="question-content">' + q.t + '</div><ul style="list-style:none;padding:0;margin:6px 0 14px">';
    q.o.forEach(function (o, oi) {
      var L = String.fromCharCode(65 + oi);
      html += '<li class="option-item" data-qi="' + qi + '" data-oi="' + oi + '" ' +
        'style="padding:6px 10px;margin:4px 0;border:1px solid #e5e7eb;border-radius:6px;cursor:pointer">' +
        '<span class="letter">' + L + '.</span> ' + o + '</li>';
    });
    html += '</ul></div>';
  });
  html += '</div>';
  wrap.innerHTML = html;
  document.body.appendChild(wrap);

  wrap.addEventListener('click', function (e) {
    var li = e.target.closest ? e.target.closest('.option-item') : null;
    if (!li) return;
    var qi = li.getAttribute('data-qi');
    if (!QS[qi].multi) {
      wrap.querySelectorAll('.option-item[data-qi="' + qi + '"]').forEach(function (x) {
        x.classList.remove('selected'); x.style.background = '';
      });
    }
    li.classList.toggle('selected');
    li.style.background = li.classList.contains('selected') ? '#dbeafe' : '';
  });

  var qs = window.ZHS ? window.ZHS.scan() : [];
  return JSON.stringify({
    mounted: !!document.querySelector('#mock-quiz'),
    scanned: qs.length,
    detail: qs.map(function (q) { return { type: q.type, stem: q.stem.slice(0, 28), opts: q.options.length }; })
  });
})();
