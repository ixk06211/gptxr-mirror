/* 独立站点后端地址（StandaloneServer.exe 的公网地址）
 * 留空 = 同源：本地 EXE 版直接用 http://127.0.0.1:9000
 * 部署到 GitHub Pages 后改成后端公网地址，例如：
 *   window.__STANDALONE_API_ORIGIN__ = 'https://api.example.com';
 * 改完重新 push 到 main 分支即可，无需重新构建前端。
 */
window.__STANDALONE_API_ORIGIN__ = '';
