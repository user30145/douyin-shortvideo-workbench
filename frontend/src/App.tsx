import { NavLink, Route, Routes, useLocation } from 'react-router-dom';
import Works from './pages/Works';
import Analysis from './pages/Analysis';
import Generation from './pages/Generation';
import Review from './pages/Review';

const nav = [['/', '账号数据采集'], ['/analysis', '账号内容及分析'], ['/generation', '剧本生成及分镜生成'], ['/review', '审核']];
const steps = [['/', '账号数据采集'], ['/analysis', '账号内容及分析'], ['/generation', '剧本生成及分镜生成'], ['/review', '审核']];

export default function App() {
  const location = useLocation();
  const activeIndex = Math.max(0, steps.findIndex(([path]) => path === '/' ? location.pathname === '/' : location.pathname.startsWith(path)));
  return <div className="shell">
    <aside>
      <div className="brand"><i>FRAME · STUDIO</i><strong>短片工作流</strong><span>AI 漫剧创作台 · V0.3</span></div>
      <nav>{nav.map(([to, label]) => <NavLink end={to === '/'} key={to} to={to}>{label}<span>→</span></NavLink>)}</nav>
    </aside>
    <main>
      <div className="rail">{steps.map(([path, label], index) => <span key={path} className={index < activeIndex ? 'done' : index === activeIndex ? 'active' : ''}>{label}</span>)}</div>
      <Routes>
        <Route path="/" element={<Works />} />
        <Route path="/analysis" element={<Analysis />} />
        <Route path="/generation" element={<Generation />} />
        <Route path="/review" element={<Review />} />
      </Routes>
    </main>
  </div>;
}
