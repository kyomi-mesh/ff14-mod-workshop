using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security.Principal;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class Workshop : Form {



 readonly string root=ToolPaths.Components();
 readonly TextBox src=new TextBox(), dst=new TextBox(), log=new TextBox(), input=new TextBox();
 readonly TextBox mother=new TextBox(), tex=new TextBox(), flat=new TextBox(), donor=new TextBox(), reverse=new TextBox();
 readonly CheckedListBox steps=new CheckedListBox();
 readonly ComboBox bodyA=new ComboBox(), bodyB=new ComboBox();
 readonly Panel detail=new Panel();
 readonly Label status=new Label(), tip=new Label(), sourceLabel=new Label();
 readonly TextBox outputPreview=new TextBox();
 readonly CheckBox advanced=new CheckBox();
 readonly Button neoBody=new Button(), rueBody=new Button();
 bool configuring;
 readonly Button run=new Button(), open=new Button(), send=new Button(), openLog=new Button(), admin=new Button();
 readonly bool elevated=IsAdministrator();
 readonly TableLayoutPanel main=new TableLayoutPanel();
 readonly Panel viewport=new Panel();
 readonly float layoutScale;
 int D(int value){return (int)Math.Ceiling(value*layoutScale);}
 static float SystemLayoutScale(){using(var g=Graphics.FromHwnd(IntPtr.Zero)){return Math.Max(1f,g.DpiY/96f);}}
 readonly List<Control> editable=new List<Control>();
 Control mr,tr,fr,dr,ar,br,rr,bodies;
 Process proc;bool busy,query;string output,logfile;
 Color ink=Color.FromArgb(31,40,50), sage=Color.FromArgb(24,99,85), light=Color.FromArgb(247,249,250);
 static readonly string[] Ops={"flat","knee","heel","texture"};
 public Workshop():this(SystemLayoutScale()){}
 internal Workshop(float scale) {
  layoutScale=scale;
  Text="FF14 二次加工台 · NeoS／Rue 自动平足测试"; var work=Screen.FromPoint(Cursor.Position).WorkingArea;
  MinimumSize=new Size(Math.Min(D(690),work.Width),Math.Min(D(500),work.Height));
  Size=new Size(Math.Min(D(920),work.Width),Math.Min(D(805),work.Height));
  StartPosition=FormStartPosition.CenterScreen;BackColor=light;ForeColor=ink;Font=new Font("Microsoft YaHei UI",10);
  AutoScaleMode=AutoScaleMode.None;
  main.Dock=DockStyle.Top;main.Padding=new Padding(D(16),D(10),D(16),D(8));main.ColumnCount=1;main.RowCount=14;
  foreach(int h in new[]{94,112,54,40,42,42,44,42,42,32,-1,40,40,48})main.RowStyles.Add(h<0?new RowStyle(SizeType.Percent,100):new RowStyle(SizeType.Absolute,D(h)));
  var header=new Panel{Dock=DockStyle.Fill};
  header.Controls.Add(new Label{Text="FF14 二次加工台",Font=new Font(Font.FontFamily,19,FontStyle.Bold),Location=new Point(D(2),0),AutoSize=true});
  header.Controls.Add(new Label{Text="一次选择，多项加工；不覆盖原包，不改 Simple Heels 设置",Location=new Point(D(4),D(38)),AutoSize=true});
  var headerGrid=new TableLayoutPanel{Dock=DockStyle.Fill,ColumnCount=2,RowCount=1,Margin=Padding.Empty};
  headerGrid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
  headerGrid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,D(185)));
  headerGrid.RowStyles.Add(new RowStyle(SizeType.Percent,100));
  headerGrid.Controls.Add(header,0,0);
  var topActions=new TableLayoutPanel{Dock=DockStyle.Fill,ColumnCount=1,RowCount=2,Margin=Padding.Empty};
  topActions.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
  topActions.RowStyles.Add(new RowStyle(SizeType.Percent,55));
  topActions.RowStyles.Add(new RowStyle(SizeType.Percent,45));
  Style(run);Style(admin);
  run.Margin=new Padding(5,4,4,2);
  admin.Text=elevated?"已在管理员模式":"管理员启动…";
  admin.Margin=new Padding(5,2,4,4);
  admin.Click+=(sender,args)=>RestartAsAdministrator();
  topActions.Controls.Add(run,0,0);topActions.Controls.Add(admin,0,1);
  headerGrid.Controls.Add(topActions,1,0);
  main.Controls.Add(headerGrid,0,0);
  main.Controls.Add(FileRow("源 MOD",src,"选择目标包…","Penumbra MOD (*.pmp)|*.pmp",sourceLabel),0,4);
  var personal=Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
  dst.Text=Setup.LastOutput(personal);
  src.TextChanged+=(s,e)=>{if(File.Exists(src.Text)&&!Directory.Exists(dst.Text))dst.Text=Path.GetDirectoryName(src.Text);RefreshUI();};
  dst.ReadOnly=true;
  var folder=Btn("选择目录");folder.Click+=(s,e)=>{
   using(var d=new FolderBrowserDialog()){if(Directory.Exists(dst.Text))d.SelectedPath=dst.Text;if(d.ShowDialog(this)==DialogResult.OK){
    dst.Text=d.SelectedPath;
    try{Setup.RememberOutput(dst.Text);}catch(Exception ex){MessageBox.Show(this,"这次仍可使用该目录，但下次不会记住："+ex.Message,"未能记住输出目录");}
   }}RefreshUI();
  };
  editable.Add(folder);main.Controls.Add(Row("输出目录",dst,folder),0,7);
  outputPreview.ReadOnly=true;outputPreview.BackColor=Color.White;main.Controls.Add(Row("将生成的新文件",outputPreview,null),0,8);
  steps.CheckOnClick=true;steps.BorderStyle=BorderStyle.FixedSingle;steps.Dock=DockStyle.Fill;
  steps.Items.AddRange(new[]{ "追加平足（无鞋，NeoS／Rue 自动识别）","修膝窝（默认 1.0 mm）","平足袜适配高跟鞋（MOD A → MOD B）","用原 MOD 贴图＋母模重做（预览）"});
  editable.Add(steps);
  steps.ItemCheck+=(s,e)=>BeginInvoke(new Action(RefreshUI));
  main.Controls.Add(Row("勾选操作",steps,null),0,1);
  var references=new TableLayoutPanel{Dock=DockStyle.Fill,ColumnCount=2,RowCount=1,Margin=Padding.Empty};
  references.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));
  references.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));
  references.RowStyles.Add(new RowStyle(SizeType.Percent,100));
  Style(neoBody);Style(rueBody);
  neoBody.AccessibleName="选择 NeoS 工程素体";rueBody.AccessibleName="选择 Rue 工程素体";
  neoBody.Click+=async(s,e)=>await PickBody(false);
  rueBody.Click+=async(s,e)=>await PickBody(true);
  references.Controls.Add(neoBody,0,0);references.Controls.Add(rueBody,1,0);
  editable.Add(neoBody);editable.Add(rueBody);
  main.Controls.Add(Row("工程素体（只需选一次）",references,null),0,2);
  RefreshBodyLabels();
  tip.Text="追加平足 → 修膝窝 → 适配高跟鞋；母模预览另存。";tip.Dock=DockStyle.Fill;tip.TextAlign=ContentAlignment.MiddleLeft;main.Controls.Add(tip,0,6);
  var mid=new Panel{Dock=DockStyle.Fill};
  log.Dock=DockStyle.Fill;log.Multiline=true;log.ScrollBars=ScrollBars.Vertical;log.ReadOnly=true;log.BackColor=Color.White;
  mid.Controls.Add(log);
  detail.Dock=DockStyle.Top;detail.AutoScroll=true;
  foreach(var body in new[]{bodyA,bodyB}){
   body.DropDownStyle=ComboBoxStyle.DropDownList;
   body.Items.AddRange(new[]{"NeoS 工程素体","Rue 工程素体（未实测）"});
   body.SelectedIndex=-1;editable.Add(body);
   body.SelectedIndexChanged+=(s,e)=>RefreshUI();
  }
  ar=Row("A 袜子体型",bodyA,null,null,110);
  br=Row("B 高跟体型",bodyB,null,null,110);
  dr=FileRow("使用的丝袜来源包（A）",donor,"选择袜子包…","Penumbra MOD (*.pmp)|*.pmp");
  main.Controls.Add(dr,0,3);
  var pair=new TableLayoutPanel{ColumnCount=2,RowCount=1,Dock=DockStyle.Fill,Margin=new Padding(0)};
  pair.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));pair.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));
  pair.RowStyles.Add(new RowStyle(SizeType.Percent,100));
  pair.Controls.Add(ar,0,0);pair.Controls.Add(br,1,0);bodies=pair;
  main.Controls.Add(bodies,0,5);
  donor.TextChanged+=(s,e)=>RefreshUI();
  rr=FileRow("手动配对（可留空）",reverse,"选配置…","JSON 配置 (*.json)|*.json");
  mother.Text="";mr=FileRow("连裤袜母模",mother,"换母模…","Blender 文件 (*.blend)|*.blend");
  tr=FileRow("贴图配置",tex,"选配置…","JSON 配置 (*.json)|*.json");
  fr=FileRow("旧版平足校准（可选）",flat,"选配置…","JSON 配置 (*.json)|*.json");
  foreach(var c in new[]{tr,mr,rr,fr}){c.Dock=DockStyle.Top;c.Height=D(39);detail.Controls.Add(c);}
    mid.Controls.Add(detail);main.Controls.Add(mid,0,10);
  advanced.Text="显示高级配置（校准配置／母模）";advanced.Dock=DockStyle.Fill;
  advanced.CheckedChanged+=(s,e)=>RefreshUI();editable.Add(advanced);main.Controls.Add(advanced,0,9);
  send.Text="提交编号";Style(send);send.Click+=(s,e)=>Send();
  input.KeyDown+=(s,e)=>{if(e.KeyCode==Keys.Enter&&query){e.SuppressKeyPress=true;Send();}};
  main.Controls.Add(Row("候选编号",input,send),0,11);
  status.Dock=DockStyle.Fill;status.TextAlign=ContentAlignment.MiddleLeft;status.Text="先选一个未加工的 .pmp，再勾选操作。";
  main.Controls.Add(status,0,12);
  var bar=new FlowLayoutPanel{Dock=DockStyle.Fill,FlowDirection=FlowDirection.RightToLeft,WrapContents=false};
  foreach(var c in new[]{open,openLog}){Style(c);c.Width=D(134);c.Height=D(36);bar.Controls.Add(c);}
  run.Text="开始加工";run.BackColor=sage;run.ForeColor=Color.White;
  run.Click+=async(s,e)=>await Execute();
  open.Text="打开结果目录";open.Click+=(s,e)=>{if(output!=null&&Directory.Exists(output))Process.Start("explorer.exe",Q(output));};
  openLog.Text="查看运行日志";openLog.Click+=(s,e)=>{if(File.Exists(logfile))Process.Start("notepad.exe",Q(logfile));else MessageBox.Show(this,"没有写盘日志，可复制窗口里的内容。","运行日志");};
    var setup=Btn("配套软件设置");setup.Width=D(136);setup.Height=D(36);
  setup.Click+=(a,e)=>{Setup.Edit(this);RefreshBodyLabels();};editable.Add(setup);bar.Controls.Add(setup);
  main.Controls.Add(bar,0,13);
  viewport.Dock=DockStyle.Fill;viewport.AutoScroll=true;viewport.Controls.Add(main);Controls.Add(viewport);
  main.MinimumSize=new Size(D(690),0);
  viewport.SizeChanged+=(s,e)=>FitViewport();
  FormClosing+=(s,e)=>{if(busy||configuring){e.Cancel=true;MessageBox.Show(this,"任务或素体配置正在处理，请先等它结束。","运行中");}};
  RefreshUI();
 }
 static bool IsAdministrator() {
  using(var id=WindowsIdentity.GetCurrent()) return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
 }
 void RestartAsAdministrator() {
  if(busy||configuring||elevated)return;
  try {
   var start=new ProcessStartInfo(Application.ExecutablePath) {
    WorkingDirectory=root,UseShellExecute=true,Verb="runas"
   };
   using(var child=Process.Start(start)){
    if(child==null)throw new InvalidOperationException("没有打开管理员窗口。");
   }
   Close();
  } catch(System.ComponentModel.Win32Exception e) {
   if(e.NativeErrorCode==1223)status.Text="已取消提权，仍在普通模式。"; else MessageBox.Show(this,"没能切到管理员模式："+e.Message,"管理员启动");
  } catch(Exception e) {
   MessageBox.Show(this,"没能切到管理员模式："+e.Message,"管理员启动");
  }
 }

 void FitViewport(){
  int fixedHeight=main.Padding.Vertical+D(132);
  foreach(RowStyle row in main.RowStyles)if(row.SizeType==SizeType.Absolute)fixedHeight+=(int)row.Height;
  int height=Math.Max(viewport.ClientSize.Height,fixedHeight);
  if(main.Height!=height)main.Height=height;
  var extent=new Size(main.MinimumSize.Width,fixedHeight);
  if(viewport.AutoScrollMinSize!=extent)viewport.AutoScrollMinSize=extent;
 }
 void Style(Button b){b.Dock=DockStyle.Fill;b.FlatStyle=FlatStyle.Flat;b.FlatAppearance.BorderColor=Color.FromArgb(188,203,207);b.BackColor=Color.White;b.Margin=new Padding(D(4),D(2),0,D(2));}
 Button Btn(string s){var b=new Button{Text=s};Style(b);return b;}
 Control Row(string label,Control entry,Control button,Label custom=null,int labelWidth=184) {
  var p=new TableLayoutPanel{Dock=DockStyle.Fill,Margin=new Padding(0,D(2),0,D(2)),ColumnCount=3,RowCount=1};
  p.RowStyles.Add(new RowStyle(SizeType.Percent,100));
  p.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,D(labelWidth)));p.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
  p.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,button==null?0:D(126)));
  var l=custom??new Label();l.Text=label;l.Dock=DockStyle.Fill;l.TextAlign=ContentAlignment.MiddleLeft;p.Controls.Add(l,0,0);
  entry.Dock=DockStyle.Fill;entry.Margin=new Padding(0,D(4),0,D(3));p.Controls.Add(entry,1,0);
  if(button!=null)p.Controls.Add(button,2,0);return p;
 }
 Control FileRow(string name,TextBox field,string caption,string filter,Label custom=null) {
  field.ReadOnly=true;var b=Btn(caption);editable.Add(b);
  b.Click+=(s,e)=>{
   using(var d=new OpenFileDialog{Filter=filter,CheckFileExists=true,Multiselect=false}){
    if(File.Exists(field.Text))d.InitialDirectory=Path.GetDirectoryName(field.Text);
    else d.InitialDirectory=Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
    if(d.ShowDialog(this)==DialogResult.OK)field.Text=d.FileName;
   }
  };
  return Row(name,field,b,custom);
 }
 bool Checked(int i){return steps.GetItemChecked(i);}
 void RefreshBodyLabels() {
  neoBody.Text=Setup.HasReference(false)?"NeoS 已配置 · 更换…":"选择 NeoS 工程素体…";
  rueBody.Text=Setup.HasReference(true)?"Rue 已配置 · 更换…":"选择 Rue 工程素体…";
 }
 async Task PickBody(bool rue) {
  configuring=true;RefreshUI();
  try {
   if(await Setup.PickReference(this,rue))status.Text=(rue?"Rue":"NeoS")+" 工程素体已保存，下次无需再选。";
  } catch(Exception ex){MessageBox.Show(this,ex.Message,"没有保存工程素体");}
  finally{configuring=false;RefreshBodyLabels();RefreshUI();}
 }
 void RefreshUI() {
  bool heel=Checked(2);
  var rows=new[]{fr,rr,mr,tr};var vis=new[]{advanced.Checked&&Checked(0),advanced.Checked&&heel,advanced.Checked&&Checked(3),advanced.Checked&&Checked(3)};
  dr.Visible=bodies.Visible=heel;
  main.RowStyles[3].Height=heel?D(42):0;
  main.RowStyles[5].Height=heel?D(42):0;
  main.RowStyles[6].Height=heel?D(56):D(44);
  sourceLabel.Text=heel?"目标的高跟包（B）":"源 MOD";
  bool mismatch=heel&&bodyA.SelectedIndex>=0&&bodyB.SelectedIndex>=0&&bodyA.SelectedIndex!=bodyB.SelectedIndex;
  bool matching=!heel||(File.Exists(donor.Text)&&bodyA.SelectedIndex>=0&&bodyA.SelectedIndex==bodyB.SelectedIndex);
  tip.Text=mismatch?"素体不匹配：NeoS 只能配 NeoS，Rue 只能配 Rue。":heel?"只适用丝袜单独做在脚槽、袜网格可与鞋／脚皮分开的 MOD。\r\n另存 B 完整包＋适配好的 A 袜子；A、B 不改。Rue 未实测。":"平足／膝窝生成完整新包；母模重做只输出预览。";
  run.Text=(Checked(0)||Checked(1)||heel)?"生成完整新包":"生成预览";
  outputPreview.Text=steps.CheckedItems.Count==0?"先勾选操作":!File.Exists(src.Text)||!Directory.Exists(dst.Text)
   ?(heel?"先选择 B，之后显示新包路径":"先选择源 MOD 和输出位置")
   :Path.Combine(Target(),(Checked(0)||Checked(1)||heel)?Path.GetFileNameWithoutExtension(src.Text)+"_加工版.pmp":"母模重做预览");
  int h=0;for(int i=0;i<rows.Length;i++){rows[i].Visible=vis[i];if(vis[i])h+=D(39);}
  detail.AutoScrollMinSize=new Size(0,h);detail.Height=Math.Min(h,D(156));detail.Visible=h>0;FitViewport();
  foreach(var c in editable)c.Enabled=!busy&&!configuring;
  admin.Enabled=!busy&&!configuring&&!elevated;
  run.Enabled=!busy&&!configuring&&File.Exists(src.Text)&&Directory.Exists(dst.Text)&&steps.CheckedItems.Count>0&&matching;
  open.Enabled=!busy&&output!=null&&Directory.Exists(output);
  send.Enabled=input.Enabled=busy&&query;
 }
 static string Q(string s) {
  var b=new StringBuilder("\"");int n=0;
  foreach(char a in s){if(a=='\\'){n++;continue;}if(a=='"'){b.Append('\\',n*2+1).Append('"');}else{b.Append('\\',n).Append(a);}n=0;}
  return b.Append('\\',n*2).Append('"').ToString();
 }
 void Add(string s) {
  if(IsDisposed)return;
  if(InvokeRequired){try{BeginInvoke(new Action<string>(Add),s);}catch(InvalidOperationException){}return;}
  if(log.TextLength>180000)log.Text=log.Text.Substring(log.TextLength-120000);
  log.AppendText(s+Environment.NewLine);
  if(s.Contains("请输入袜网格编号")||s.Contains("GUI_CHOICE_REQUIRED")){query=true;status.Text="请按日志选候选编号，或空白提交取消。";RefreshUI();input.Focus();}
 }
 void Send() {
  if(proc==null||!query)return;
  try{proc.StandardInput.WriteLine(input.Text);proc.StandardInput.Flush();input.Clear();query=false;RefreshUI();}
  catch(Exception e){Add(e.Message);}
 }
 string Target() {
  string stem=Path.GetFileNameWithoutExtension(src.Text)+"_加工结果";
  for(int i=1;i<1000;i++){
   string p=Path.Combine(dst.Text,stem+(i==1?"":"_"+i.ToString("00")));
   if(!Directory.Exists(p)&&!File.Exists(p))return p;
  }
  throw new IOException("没有可用的新输出目录。");
 }
 async Task Execute() {
  log.Clear();
  try{
      if(!File.Exists(Path.Combine(root,"batch_engine_v3.py")))
    throw new IOException("程序组件找不到。请先把 ZIP 全部解压，不要只复制 EXE。");
   var settings=Setup.Resolved(Checked(1)||Checked(3)); string py=Setup.Python(settings);
   var selected=new List<string>();for(int i=0;i<4;i++)if(Checked(i))selected.Add(Ops[i]);
   string to=Target();
   var args=new List<string>{Path.Combine(root,"batch_engine_v3.py"),src.Text,to,"--steps",String.Join(",",selected)};
   if(Checked(0)&&flat.Text.Length>0){args.Add("--flat-profile");args.Add(flat.Text);}
   if(Checked(2)){
    args.Add("--donor");args.Add(donor.Text);
    args.Add("--donor-body");args.Add(bodyA.SelectedIndex==1?"rue":"neo");
    args.Add("--target-body");args.Add(bodyB.SelectedIndex==1?"rue":"neo");
    if(reverse.Text.Length>0){args.Add("--reverse-profile");args.Add(reverse.Text);}
   }
   if(Checked(3)){args.Add("--mother");args.Add(mother.Text);if(tex.Text.Length>0){args.Add("--texture-profile");args.Add(tex.Text);}}
   var j=new ProcessStartInfo(py,String.Join(" ",args.ConvertAll(Q))){
    WorkingDirectory=root,CreateNoWindow=true,UseShellExecute=false,RedirectStandardOutput=true,RedirectStandardError=true,
    RedirectStandardInput=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
   foreach(var value in settings)if(!String.IsNullOrEmpty(value.Value))j.EnvironmentVariables[value.Key]=value.Value;
   j.EnvironmentVariables["PYTHONUTF8"]="1";j.EnvironmentVariables["PYTHONUNBUFFERED"]="1";j.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";
   busy=true;query=false;output=null;logfile=null;status.Text="开始核对素材……";RefreshUI();
   if(Checked(2)){Add("A · 袜子来源："+donor.Text);Add("B · 目标高跟："+src.Text);Add("输出是完整的 B 副本加适配后的 A 袜子。A／B 不修改。");}else Add("源："+src.Text);Add("结果目录："+to);
   using(var r=new Process{StartInfo=j}){
    proc=r;r.OutputDataReceived+=(s,e)=>{if(e.Data!=null)Add(e.Data);};r.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)Add(e.Data);};
    r.Start();r.BeginOutputReadLine();r.BeginErrorReadLine();await Task.Run(new Action(r.WaitForExit));
    if(r.ExitCode==0&&Directory.Exists(to)){output=to;status.Text="全部完成，可以打开结果目录。";}
    else status.Text="已停止，未发布部分结果。请查看日志。";
   }
  }catch(Exception e){Add("已停止："+e.Message);status.Text="没有生成结果，请看日志。";}
  finally{
   proc=null;busy=false;query=false;
   try{
    string p=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"FF14Workshop","Logs");
    Directory.CreateDirectory(p);logfile=Path.Combine(p,DateTime.Now.ToString("yyyyMMdd_HHmmss_fff")+".txt");
    File.WriteAllText(logfile,log.Text,new UTF8Encoding(true));
   }catch(IOException){Add("日志无法保存，你可以复制窗口内文字。");}
    catch(UnauthorizedAccessException){Add("日志目录不可写，你可以复制窗口内文字。");}
   RefreshUI();
  }
 }
 [STAThread] static int Main(string[] args) {
  Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
  using(var f=new Workshop()){if(args.Length==1&&args[0]=="--selfcheck"){
    var h=f.Handle;
    f.steps.SetItemChecked(2,true);f.RefreshUI();
    return h!=IntPtr.Zero&&f.sourceLabel.Text.Contains("目标的高跟包")&&f.main.GetRow(f.dr)==2&&f.tip.Text.Contains("丝袜单独做在脚槽")&&f.tip.Text.Contains("A、B 不改")?0:2;
   }Application.Run(f);}
  return 0;
 }
}








internal static class ToolPaths {
 internal static string Components() {
  var app=AppDomain.CurrentDomain.BaseDirectory;
  var packed=Path.Combine(app,"程序组件");
  return Directory.Exists(packed)?packed:app;
 }
 internal static string FindInstalled(string fileName,string productFolder) {
  var paths=new List<string>();
  try {
   foreach(var key in new[]{"ProgramFiles","ProgramW6432"}) {
    var home=Environment.GetEnvironmentVariable(key);
    if(String.IsNullOrEmpty(home))continue;
    var folder=Path.Combine(home,productFolder);
    paths.Add(Path.Combine(folder,fileName));
    if(Directory.Exists(folder)){
     var versions=Directory.GetDirectories(folder);
     Array.Sort(versions,StringComparer.OrdinalIgnoreCase);Array.Reverse(versions);
     foreach(var p in versions)paths.Add(Path.Combine(p,fileName));
    }
   }
  } catch(UnauthorizedAccessException){} catch(IOException){}
  if(fileName=="blender.exe"){
   try {
    var steam=Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\Software\Valve\Steam","SteamPath",null) as string;
    if(!String.IsNullOrEmpty(steam)&&Path.IsPathRooted(steam))paths.Add(Path.Combine(steam,"steamapps","common","Blender",fileName));
   } catch(UnauthorizedAccessException){} catch(System.Security.SecurityException){}
  }
  foreach(var p in paths)if(File.Exists(p))return p;
  return "";
 }
}


internal static class Setup {
 static readonly string[] Keys={"FF14_BLENDER","FF14_TEXTOOLS","FF14_XIVPY_ROOT","FF14_NEOS_REF","FF14_FLAT_CALIBRATION","FF14_RUE_REF"};
 static readonly string[] Labels={"Blender 程序", "TexTools 控制台", "XIV Instant Edit 脚本目录", "NeoS 脚型（自动平足／袜鞋适配）", "已验证平足校准目录（可选）","Rue 工程脚型（可选）"};
 static readonly string[] Filters={"blender.exe|blender.exe","ConsoleTools.exe|ConsoleTools.exe",null,"配对脚型 (*.npz)|*.npz",null,"Rue 配对脚型 (*.npz)|*.npz"};
 static readonly string LegacyFile=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"工具设置.local.txt");
 static readonly string Preferences=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"FF14Workshop");
 static readonly string FileName=Path.Combine(Preferences,"工具设置.local.txt");
 const string OutputKey="LAST_OUTPUT";
 static void LoadFrom(Dictionary<string,string> vals,string path){
  if(!File.Exists(path))return;
  foreach(string row in File.ReadAllLines(path,Encoding.UTF8)){
   int t=row.IndexOf('=');if(t<=0)continue;
   string k=row.Substring(0,t);
   if(k==OutputKey||Array.IndexOf(Keys,k)>=0)vals[k]=row.Substring(t+1);
  }
 }
 static Dictionary<string,string> SavedValues(){
  var vals=new Dictionary<string,string>();
  LoadFrom(vals,LegacyFile);
  try{LoadFrom(vals,FileName);}catch(IOException){}catch(UnauthorizedAccessException){}
  return vals;
 }
 internal static void SaveTo(string path,Dictionary<string,string> vals){
  Directory.CreateDirectory(Path.GetDirectoryName(path));
  var rows=new List<string>();
  foreach(string k in Keys)rows.Add(k+"="+Read(vals,k));
  rows.Add(OutputKey+"="+Read(vals,OutputKey));
  string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
  try{
   File.WriteAllLines(temp,rows.ToArray(),new UTF8Encoding(false));
   if(File.Exists(path))File.Replace(temp,path,null);
   else File.Move(temp,path);
  } finally{if(File.Exists(temp))File.Delete(temp);}
 }
 internal static string LastOutput(string fallback){
  string path=Read(SavedValues(),OutputKey);
  return Directory.Exists(path)?path:Directory.Exists(fallback)?fallback:"";
 }
 internal static void RememberOutput(string path){
  var vals=SavedValues();vals[OutputKey]=path;SaveTo(FileName,vals);
 }
 internal static bool HasReference(bool rue){return File.Exists(Read(SavedValues(),Keys[rue?5:3]));}
 internal static async Task<bool> PickReference(IWin32Window parent,bool isRue){
  var vals=Values();
  string local=Read(vals,Keys[0]);
  if(!File.Exists(local))throw new IOException("没找到 Blender。请先在「配套软件设置」选择 blender.exe。");
  string blend;
  using(var src=new OpenFileDialog{Title=(isRue?"选择 Rue":"选择 NeoS")+" 工程素体",Filter="Blender 工程 (*.blend)|*.blend",CheckFileExists=true}){
   if(src.ShowDialog(parent)!=DialogResult.OK)return false;
   blend=src.FileName;
  }
  string target=await ExtractReference(local,blend,isRue);
  vals=SavedValues();
  vals[Keys[isRue?5:3]]=target;
  SaveTo(FileName,vals);
  return true;
 }
 internal static async Task<string> ExtractReference(string local,string blend,bool isRue){
      var cache=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"FF14Workshop","FootReferences");
      Directory.CreateDirectory(cache);
      var target=Path.Combine(cache,(isRue?"Rue-":"NeoS-")+Guid.NewGuid().ToString("N")+".npz");
      string script=Path.Combine(ToolPaths.Components(),isRue?"extract_rue_reference.py":"extract_reference.py");
      Func<string,string> q=x=>"\""+x+"\"";
      var psi=new ProcessStartInfo(local,"-b --factory-startup --disable-autoexec "+q(blend)+" --python-exit-code 1 --python "+q(script)+" -- "+q(target)){
       UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,
       StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
      using(var job=Process.Start(psi)){
       var so=job.StandardOutput.ReadToEndAsync();var se=job.StandardError.ReadToEndAsync();
       await Task.Run(new Action(job.WaitForExit));await Task.WhenAll(so,se);
       if(job.ExitCode!=0||!File.Exists(target)){
        string why=se.Result;int i=why.LastIndexOf("REF_ERROR: ",StringComparison.Ordinal);
        if(i>=0)why=why.Substring(i+11).Trim();else if(why.Length>900)why=why.Substring(why.Length-900);
        throw new IOException(why.Length>0?why:"参照没有生成，请确认 Blender 和所选体型的工程文件。");
       }
      }
  return target;
 }
 static Dictionary<string,string> Values(){
  var vals=SavedValues();
  if(!File.Exists(Read(vals,Keys[0]))){var b=ToolPaths.FindInstalled("blender.exe","Blender Foundation");if(b.Length>0)vals[Keys[0]]=b;}
  if(!File.Exists(Read(vals,Keys[1]))){var t=ToolPaths.FindInstalled("ConsoleTools.exe","TexTools");if(t.Length>0)vals[Keys[1]]=t;}
  return vals;
 }
 static string Read(Dictionary<string,string> d,string k){string p;return d.TryGetValue(k,out p)?p:"";}
 internal static string Python(Dictionary<string,string> d){
  string b=Read(d,Keys[0]);if(!File.Exists(b))throw new IOException("请先在「配套软件设置」选择 blender.exe。");
  foreach(string p in Directory.GetDirectories(Path.GetDirectoryName(b))){
   string py=Path.Combine(p,"python","bin","python.exe");
   if(File.Exists(py))return py;
  }
  throw new IOException("没找到 Blender 附带的 Python。请选 Blender 安装目录下的 blender.exe，不是快捷方式。");
 }
 internal static Dictionary<string,string> Resolved(bool requireTexTools){
  var d=Values();Python(d);
  if(requireTexTools&&!File.Exists(Read(d,Keys[1])))throw new IOException("请在「配套软件设置」选择已配置好游戏路径的 ConsoleTools.exe。");
  return d;
 }
 internal static void Edit(IWin32Window parent){
  var d=Values();
  float scale;using(var g=Graphics.FromHwnd(IntPtr.Zero)){scale=Math.Max(1f,g.DpiY/96f);}
  Func<int,int> dp=n=>(int)Math.Ceiling(n*scale);
  var wa=Screen.FromPoint(Cursor.Position).WorkingArea;
  using(var f=new Form{Text="配套软件设置",StartPosition=FormStartPosition.CenterParent,AutoScaleMode=AutoScaleMode.None,Size=new Size(Math.Min(dp(790),wa.Width),Math.Min(dp(465),wa.Height)),MinimumSize=new Size(Math.Min(dp(620),wa.Width),Math.Min(dp(300),wa.Height))}){
   var scroll=new Panel{Dock=DockStyle.Fill,AutoScroll=true,AutoScrollMinSize=new Size(dp(570),dp(370))};
   var t=new TableLayoutPanel{Dock=DockStyle.Top,Height=dp(370),Padding=new Padding(dp(12)),ColumnCount=3,RowCount=8};
   t.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,dp(205)));t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));t.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,dp(92)));
   for(int i=0;i<Keys.Length;i++)t.RowStyles.Add(new RowStyle(SizeType.Absolute,dp(46)));
   t.RowStyles.Add(new RowStyle(SizeType.Absolute,dp(26)));t.RowStyles.Add(new RowStyle(SizeType.Percent,100));
   var fields=new TextBox[Keys.Length];
   for(int i=0;i<Keys.Length;i++){
    int j=i;var box=new TextBox{Dock=DockStyle.Fill,Text=Read(d,Keys[i]),Margin=new Padding(0,5,5,4)};fields[i]=box;
    t.Controls.Add(new Label{Text=Labels[i],Dock=DockStyle.Fill,TextAlign=ContentAlignment.MiddleLeft},0,i);
    t.Controls.Add(box,1,i);
    var pick=new Button{Text="选择…",Dock=DockStyle.Fill};
    pick.Click+=(s,e)=>{
     if(Filters[j]!=null){using(var x=new OpenFileDialog{Filter=Filters[j],CheckFileExists=true}){if(x.ShowDialog(f)==DialogResult.OK)box.Text=x.FileName;}}
     else{using(var x=new FolderBrowserDialog()){if(x.ShowDialog(f)==DialogResult.OK)box.Text=x.SelectedPath;}}
    };
    t.Controls.Add(pick,2,i);
   }

   var note=new Label{Text="首次配置工程素体请用主界面的 NeoS／Rue 按钮。这里可设置配套工具或选择已有脚型参照。",Dock=DockStyle.Fill};
   t.Controls.Add(note,0,6);t.SetColumnSpan(note,3);
   var save=new Button{Text="保存设置",Dock=DockStyle.Fill};
   save.Click+=(s,e)=>{try{
    var vals=SavedValues();for(int i=0;i<Keys.Length;i++)vals[Keys[i]]=fields[i].Text.Trim().Trim('"');
    SaveTo(FileName,vals);f.DialogResult=DialogResult.OK;
   }catch(Exception ex){MessageBox.Show(f,ex.Message,"设置未保存");}};
   t.Controls.Add(save,2,7);scroll.Controls.Add(t);f.Controls.Add(scroll);f.ShowDialog(parent);
  }
 }
}
