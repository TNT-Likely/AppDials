import { lazy, Suspense, useLayoutEffect, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Icon } from "../components/Icon";
import { isEnglish, LanguageSwitch, t } from "../i18n";
import { chapters } from "./chapters";
import "./site.css";

const Select = lazy(() => import("../components/controls").then(module => ({ default: module.Select })));
const repo = "https://github.com/TNT-Likely/AppDials";
const guideTitle = t("User guide", "使用指南");

function Frame({ title, children }: { title: string; children: ReactNode }) {
  useLayoutEffect(() => {
    const previous = document.title;
    document.title = title;
    window.scrollTo(0, 0);
    return () => { document.title = previous; };
  }, [title]);

  return (
    <div className="ad-site">
      <header className="ad-bar">
        <Link className="brand" to="/"><span className="dial-mark" />AppDials</Link>
        <nav aria-label={t("Main navigation", "主导航")}>
          <Link to="/guide">{guideTitle}</Link>
          <a className="ad-repo" href={repo}>GitHub <Icon name="open" size={14} /></a>
          <LanguageSwitch />
          <Link className="ad-button" to="/demo/overview">{t("Live demo", "在线演示")}</Link>
        </nav>
      </header>
      {children}
      <footer className="ad-bar">
        <a href={repo + "/releases/tag/v" + __APP_VERSION__}>AppDials {__APP_VERSION__}</a>
        <a href={repo + "/blob/main/LICENSE"}>AGPL-3.0-only</a>
        <a href={repo}>GitHub</a>
        <Link to="/guide">{guideTitle}</Link>
      </footer>
    </div>
  );
}

function screenshot(name: string) {
  return "./images/" + name + (isEnglish ? "" : "-zh") + ".png";
}

const examples = [
  {
    route: "portfolio", image: "all-apps", height: 1448,
    title: t("Which app needs you today?", "今天该先看哪款应用？"),
    body: t("Start with the daily brief. Follow a spike in crashes, a late report or a new low rating back to the app that needs attention.",
      "从每日简报开始，看看哪款应用崩溃增多、报表延迟或收到新差评，点开就能追查原因。"),
    action: t("Explore all apps", "查看全部应用"),
  },
  {
    route: "revenue", image: "revenue", height: 1506,
    title: t("What changed your proceeds?", "收益为什么变了？"),
    body: t("Compare two periods of App Store sales. Open a product to see daily purchases, refunds and adjustments behind the change.",
      "对比两个周期的 App Store 销售额，展开商品，逐日核对购买、退款和调整记录。"),
    action: t("Explore revenue", "查看收入分析"),
  },
];

const tools = [
  ["inbox", t("Review inbox", "评论收件箱"), t("Find reviews from a release and record the version that fixed each issue.", "筛选某个版本的评论，记录每个问题在哪一版修复。")],
  ["import", t("Monthly & yearly recaps", "月度与年度成绩单"), t("Drop in a store report, hide any private details and download a PNG.", "拖入商店报表，选择要隐藏的信息，下载高清 PNG 图片。")],
  ["profile", t("Public profile", "公开主页"), t("Choose the metrics you want to publish on your app’s page.", "挑选愿意公开的指标，展示在应用主页上。")],
];

export default function Site() {
  return (
    <Frame title={t("AppDials — Self-hosted analytics for indie developers", "AppDials · 独立开发者的自托管应用看板")}>
      <main>
        <section className="ad-hero">
          <Link className="ad-news" to="/guide?section=new">{t(`New in ${__APP_VERSION__}`, `${__APP_VERSION__} 新功能`)} <Icon name="next" size={14} /></Link>
          <h1>{t("Your apps, ", "你的应用，")}<span>{t("at a glance.", "一目了然。")}</span></h1>
          <p>{t("A self-hosted dashboard for indie developers. Bring App Store and Google Play reports together with GitHub activity. No SDK required.",
            "为独立开发者打造的自托管看板。汇集 App Store、Google Play 和 GitHub 数据，追踪下载、收入和评论，无需集成 SDK。")}</p>
          <div className="ad-actions">
            <Link className="ad-button" to="/demo/import">{t("Create a yearly recap", "生成年度成绩单")} <Icon name="next" /></Link>
            <Link className="ad-button ad-secondary" to="/guide?section=docker">{t("Install with Docker", "用 Docker 部署")}</Link>
          </div>
          <p className="ad-recap-note">{t("Recaps are free. No account or server needed. Your store reports stay in your browser.",
            "免费生成成绩单，无需注册或部署。商店报表仅在本机浏览器中处理。")}</p>
          <figure>
            <Link to="/demo/overview">
              <img src={screenshot("overview")} width="2160" height="1440" fetchPriority="high"
                alt={t("Explore the Orbit Notes demo dashboard with download trends and acquisition sources", "打开 Orbit Notes 演示看板，查看下载趋势和获客来源")} />
            </Link>
            <figcaption>{t("Orbit Notes is a fictional app. Explore the sample data without signing in.", "Orbit Notes 为虚构应用，无需登录即可体验示例数据。")}</figcaption>
          </figure>
        </section>
        {examples.map(example => (
          <section key={example.route} className="ad-example">
            <div>
              <h2>{example.title}</h2>
              <p>{example.body}</p>
              <Link to={"/demo/" + example.route}>{example.action} →</Link>
            </div>
            <a href={screenshot(example.image)}>
              <img loading="lazy" src={screenshot(example.image)} width="2160" height={example.height}
                alt={example.action + t(" at full resolution", "原图")} />
            </a>
          </section>
        ))}
        <section className="ad-tools">
          {tools.map(([route, title, body]) => (
            <Link key={route} to={"/demo/" + route}>
              <h2>{title} <Icon name="open" /></h2>
              <p>{body}</p>
            </Link>
          ))}
        </section>
        <section className="ad-host">
          <h2>{t("Keep your data on your server.", "把数据留在自己的服务器上。")}</h2>
          <p>{t("Inspect a file in your browser or connect your accounts for scheduled updates. AppDials encrypts saved credentials and stores the database and original reports on your own disk.",
            "在浏览器中查看本地报表，或连接平台账号定时更新。AppDials 加密保存凭据，数据库和原始报表都存放在自己的磁盘上。")}</p>
          <div className="ad-actions">
            <Link className="ad-button" to="/guide?section=docker">{t("Get started", "开始部署")}</Link>
            <Link to="/demo/import">{t("Import a local report", "导入本地报表")} →</Link>
          </div>
        </section>
      </main>
    </Frame>
  );
}

export function Guide() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const index = Math.max(0, chapters.findIndex(item => item.id === params.get("section")));
  const chapter = chapters[index];
  const previous = chapters[index - 1];
  const next = chapters[index + 1];
  return (
    <Frame title={chapter.title + " · " + guideTitle + " · AppDials"}>
      <main className="ad-docs">
        <nav aria-label={guideTitle}>
          <strong>{guideTitle}</strong>
          <Suspense fallback={null}>
            <Select aria-label={guideTitle} value={chapter.id} onChange={id => navigate("?section=" + id)}
              options={chapters.map(item => ({ value: item.id, label: item.title }))} />
          </Suspense>
          {chapters.map(item => (
            <Link key={item.id} aria-current={item === chapter ? "page" : undefined} to={"?section=" + item.id}>{item.title}</Link>
          ))}
        </nav>
        <article key={chapter.id}>
          <h1>{chapter.title}</h1>
          {chapter.content}
          <nav aria-label={t("Guide pages", "前后章节")}>
            {previous && <Link rel="prev" to={"?section=" + previous.id}>← {previous.title}</Link>}
            {next && <Link rel="next" to={"?section=" + next.id}>{next.title} →</Link>}
          </nav>
        </article>
      </main>
    </Frame>
  );
}
