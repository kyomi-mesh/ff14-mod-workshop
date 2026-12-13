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
 readonly Button run=new Button(), open=new Button(), send=new Button(), openLog=new Button(), admin=new Button();
 readonly bool elevated=IsAdministrator();
 readonly TableLayoutPanel main=new TableLayoutPanel();
 readonly List<Control> editable=new List<Control>();
 Control mr,tr,fr,dr,ar,br,rr,bodies;
 Process proc;bool busy,query;string output,logfile;
 Color ink=Color.FromArgb(31,40,50), sage=Color.FromArgb(24,99,85), light=Color.FromArgb(247,249,250);
 static readonly string[] Ops={"flat","knee","heel","texture"};
 public Workshop() {
  Text="FF14 二次加工台 · NeoS／Rue 自动平足测试"; Size=new Size(920,805);MinimumSize=new Size(770,690);
  StartPosition=FormStartPosition.CenterScreen;BackColor=light;ForeColor=ink;Font=new Font("Microsoft YaHei UI",10);
  AutoScaleMode=AutoScaleMode.Font;
  main.Dock=DockStyle.Fill;main.Padding=new Padding(16,10,16,8);main.ColumnCount=1;main.RowCount=13;
  foreach(int h in new[]{94,104,40,40,42,44,40,40,28,-1,36,38,45})main.RowStyles.Add(h<0?new RowStyle(SizeType.Percent,100):new RowStyle(SizeType.Absolute,h));
  var header=new Panel{Dock=DockStyle.Fill};
  header.Controls.Add(new Label{Text="FF14 二次加工台",Font=new Font(Font.FontFamily,19,FontStyle.Bold),Location=new Point(2,0),AutoSize=true});
  header.Controls.Add(new Label{Text="一次选择，多项加工；不覆盖原包，不改 Simple Heels 设置",Location=new Point(4,36),AutoSize=true});
  var headerGrid=new TableLayoutPanel{Dock=DockStyle.Fill,ColumnCount=2,RowCount=1,Margin=Padding.Empty};
  headerGrid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
  headerGrid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,185));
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
  main.Controls.Add(FileRow("源 MOD",src,"选择目标包…","Penumbra MOD (*.pmp)|*.pmp",sourceLabel),0,3);
  var personal=Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
  if(Directory.Exists(personal))dst.Text=personal;
  src.TextChanged+=(s,e)=>{if(File.Exists(src.Text)&&!Directory.Exists(dst.Text))dst.Text=Path.GetDirectoryName(src.Text);RefreshUI();};
  dst.ReadOnly=true;
  var folder=Btn("选择目录");folder.Click+=(s,e)=>{
   using(var d=new FolderBrowserDialog()){if(Directory.Exists(dst.Text))d.SelectedPath=dst.Text;if(d.ShowDialog(this)==DialogResult.OK)dst.Text=d.SelectedPath;}RefreshUI();
  };
  editable.Add(folder);main.Controls.Add(Row("输出目录",dst,folder),0,6);
  outputPreview.ReadOnly=true;outputPreview.BackColor=Color.White;main.Controls.Add(Row("将生成的新文件",outputPreview,null),0,7);
  steps.CheckOnClick=true;steps.BorderStyle=BorderStyle.FixedSingle;steps.Dock=DockStyle.Fill;
  steps.Items.AddRange(new[]{ "追加平足（无鞋，NeoS／Rue 自动识别）","修膝窝（默认 1.0 mm）","平足袜适配高跟鞋（MOD A → MOD B）","用原 MOD 贴图＋母模重做（预览）"});
  editable.Add(steps);
  steps.ItemCheck+=(s,e)=>BeginInvoke(new Action(RefreshUI));
  main.Controls.Add(Row("勾选操作",steps,null),0,1);
  tip.Text="追加平足 → 修膝窝 → 适配高跟鞋；母模预览另存。";tip.Dock=DockStyle.Fill;tip.TextAlign=ContentAlignment.MiddleLeft;main.Controls.Add(tip,0,5);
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
  main.Controls.Add(dr,0,2);
  var pair=new TableLayoutPanel{ColumnCount=2,RowCount=1,Dock=DockStyle.Fill,Margin=new Padding(0)};
  pair.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));pair.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));
  pair.Controls.Add(ar,0,0);pair.Controls.Add(br,1,0);bodies=pair;
  main.Controls.Add(bodies,0,4);
  donor.TextChanged+=(s,e)=>RefreshUI();
  rr=FileRow("手动配对（可留空）",reverse,"选配置…","JSON 配置 (*.json)|*.json");
  mother.Text="";mr=FileRow("连裤袜母模",mother,"换母模…","Blender 文件 (*.blend)|*.blend");
  tr=FileRow("贴图配置",tex,"选配置…","JSON 配置 (*.json)|*.json");
  fr=FileRow("平足配置",flat,"选配置…","JSON 配置 (*.json)|*.json");
  foreach(var c in new[]{tr,mr,rr,fr}){c.Dock=DockStyle.Top;c.Height=37;detail.Controls.Add(c);}
    mid.Controls.Add(detail);main.Controls.Add(mid,0,9);
  advanced.Text="显示高级配置（校准配置／母模）";advanced.Dock=DockStyle.Fill;
  advanced.CheckedChanged+=(s,e)=>RefreshUI();editable.Add(advanced);main.Controls.Add(advanced,0,8);
  send.Text="提交编号";Style(send);send.Click+=(s,e)=>Send();
  input.KeyDown+=(s,e)=>{if(e.KeyCode==Keys.Enter&&query){e.SuppressKeyPress=true;Send();}};
  main.Controls.Add(Row("候选编号",input,send),0,10);
  status.Dock=DockStyle.Fill;status.TextAlign=ContentAlignment.MiddleLeft;status.Text="先选一个未加工的 .pmp，再勾选操作。";
  main.Controls.Add(status,0,11);
  var bar=new FlowLayoutPanel{Dock=DockStyle.Fill,FlowDirection=FlowDirection.RightToLeft,WrapContents=false};
  foreach(var c in new[]{open,openLog}){Style(c);c.Width=134;c.Height=34;bar.Controls.Add(c);}
  run.Text="开始加工";run.BackColor=sage;run.ForeColor=Color.White;
  run.Click+=async(s,e)=>await Execute();
  open.Text="打开结果目录";open.Click+=(s,e)=>{if(output!=null&&Directory.Exists(output))Process.Start("explorer.exe",Q(output));};
  openLog.Text="查看运行日志";openLog.Click+=(s,e)=>{if(File.Exists(logfile))Process.Start("notepad.exe",Q(logfile));else MessageBox.Show(this,"没有写盘日志，可复制窗口里的内容。","运行日志");};
    var setup=Btn("配套软件设置");setup.Width=136;setup.Height=34;
  setup.Click+=(a,e)=>Setup.Edit(this);editable.Add(setup);bar.Controls.Add(setup);
  main.Controls.Add(bar,0,12);Controls.Add(main);
  FormClosing+=(s,e)=>{if(busy){e.Cancel=true;MessageBox.Show(this,"任务仍在处理，请先等它结束。","运行中");}};
  RefreshUI();
 }
 static bool IsAdministrator() {
  using(var id=WindowsIdentity.GetCurrent()) return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
 }
 void RestartAsAdministrator() {
  if(busy||elevated)return;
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

 void Style(Button b){b.Dock=DockStyle.Fill;b.FlatStyle=FlatStyle.Flat;b.FlatAppearance.BorderColor=Color.FromArgb(188,203,207);b.BackColor=Color.White;b.Margin=new Padding(4,2,0,2);}
 Button Btn(string s){var b=new Button{Text=s};Style(b);return b;}
 Control Row(string label,Control entry,Control button,Label custom=null,int labelWidth=184) {
  var p=new TableLayoutPanel{Dock=DockStyle.Fill,Margin=new Padding(0,2,0,2),ColumnCount=3,RowCount=1};
  p.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,labelWidth));p.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
  p.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,button==null?0:121));
  var l=custom??new Label();l.Text=label;l.Dock=DockStyle.Fill;l.TextAlign=ContentAlignment.MiddleLeft;p.Controls.Add(l,0,0);
  entry.Dock=DockStyle.Fill;entry.Margin=new Padding(0,4,0,3);p.Controls.Add(entry,1,0);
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
 void RefreshUI() {
  bool heel=Checked(2);
  var rows=new[]{fr,rr,mr,tr};var vis=new[]{advanced.Checked&&Checked(0),advanced.Checked&&heel,advanced.Checked&&Checked(3),advanced.Checked&&Checked(3)};
  dr.Visible=bodies.Visible=heel;
  main.RowStyles[2].Height=heel?40:0;
  main.RowStyles[4].Height=heel?42:0;
  main.RowStyles[5].Height=heel?56:44;
  sourceLabel.Text=heel?"目标的高跟包（B）":"源 MOD";
  bool mismatch=heel&&bodyA.SelectedIndex>=0&&bodyB.SelectedIndex>=0&&bodyA.SelectedIndex!=bodyB.SelectedIndex;
  bool matching=!heel||(File.Exists(donor.Text)&&bodyA.SelectedIndex>=0&&bodyA.SelectedIndex==bodyB.SelectedIndex);
  tip.Text=mismatch?"素体不匹配：NeoS 只能配 NeoS，Rue 只能配 Rue。":heel?"只适用丝袜单独做在脚槽、袜网格可与鞋／脚皮分开的 MOD。\r\n另存 B 完整包＋适配好的 A 袜子；A、B 不改。Rue 未实测。":"平足／膝窝生成完整新包；母模重做只输出预览。";
  run.Text=(Checked(0)||Checked(1)||heel)?"生成完整新包":"生成预览";
  outputPreview.Text=steps.CheckedItems.Count==0?"先勾选操作":!File.Exists(src.Text)||!Directory.Exists(dst.Text)
   ?(heel?"先选择 B，之后显示新包路径":"先选择源 MOD 和输出位置")
   :Path.Combine(Target(),(Checked(0)||Checked(1)||heel)?Path.GetFileNameWithoutExtension(src.Text)+"_加工版.pmp":"母模重做预览");
  int h=0;for(int i=0;i<rows.Length;i++){rows[i].Visible=vis[i];if(vis[i])h+=37;}
  detail.AutoScrollMinSize=new Size(0,h);detail.Height=Math.Min(h,153);detail.Visible=h>0;
  foreach(var c in editable)c.Enabled=!busy;
  admin.Enabled=!busy&&!elevated;
  run.Enabled=!busy&&File.Exists(src.Text)&&Directory.Exists(dst.Text)&&steps.CheckedItems.Count>0&&matching;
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
 static readonly string FileName=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"工具设置.local.txt");
 static Dictionary<string,string> Values(){
  var vals=new Dictionary<string,string>();
  if(File.Exists(FileName))foreach(string row in File.ReadAllLines(FileName,Encoding.UTF8)){
   int t=row.IndexOf('=');if(t>0&&Array.IndexOf(Keys,row.Substring(0,t))>=0)vals[row.Substring(0,t)]=row.Substring(t+1);
  }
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
  using(var f=new Form{Text="配套软件设置",StartPosition=FormStartPosition.CenterParent,Size=new Size(780,510),MinimumSize=new Size(680,470),AutoScroll=true}){
   var t=new TableLayoutPanel{Dock=DockStyle.Fill,Padding=new Padding(12),ColumnCount=3,RowCount=9};
   t.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,200));t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));t.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,90));
   for(int i=0;i<Keys.Length;i++)t.RowStyles.Add(new RowStyle(SizeType.Absolute,42));
   t.RowStyles.Add(new RowStyle(SizeType.Absolute,50));t.RowStyles.Add(new RowStyle(SizeType.Absolute,50));t.RowStyles.Add(new RowStyle(SizeType.Absolute,40));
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

   var label=new Label{Text="选下面的 .blend，程序自动提取脚型；右侧也可选择已有参照。只用哪种就选哪种。",Dock=DockStyle.Fill};
   t.Controls.Add(label,0,6);t.SetColumnSpan(label,3);
   var save=new Button{Text="保存设置",Dock=DockStyle.Fill}; var extract=new Button{Text="选择 NeoS 工程素体 (.blend)",Dock=DockStyle.Fill};
   var rueExtract=new Button{Text="选择 Rue 工程素体 (.blend)",Dock=DockStyle.Fill};
   Func<bool,Task> extractFor=async(isRue)=>{
    try {
     var local=fields[0].Text.Trim();
     if(!File.Exists(local))throw new IOException("请先在上面选择 Blender 的 blender.exe。");
     using(var src=new OpenFileDialog{Title=(isRue?"Rue":"NeoS")+" 工程素体",Filter="Blender 工程 (*.blend)|*.blend",CheckFileExists=true}){
      if(src.ShowDialog(f)!=DialogResult.OK)return;
      var cache=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"FF14Workshop","FootReferences");
      Directory.CreateDirectory(cache);
      var target=Path.Combine(cache,(isRue?"Rue-":"NeoS-")+Guid.NewGuid().ToString("N")+".npz");
      extract.Enabled=rueExtract.Enabled=save.Enabled=false;
      string script=Path.Combine(ToolPaths.Components(),isRue?"extract_rue_reference.py":"extract_reference.py");
      Func<string,string> q=x=>"\""+x+"\"";
      var psi=new ProcessStartInfo(local,"-b --factory-startup --disable-autoexec "+q(src.FileName)+" --python-exit-code 1 --python "+q(script)+" -- "+q(target)){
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
      fields[isRue?5:3].Text=target;
      MessageBox.Show(f,"脚型参照已生成。点「保存设置」即可使用。","完成");
     }
    }catch(Exception ex){MessageBox.Show(f,ex.Message,"没有生成脚型");}
    finally{extract.Enabled=rueExtract.Enabled=save.Enabled=true;}
   };
   extract.Click+=async(sender,args)=>await extractFor(false);
   rueExtract.Click+=async(sender,args)=>await extractFor(true);
   var buttons=new TableLayoutPanel{ColumnCount=2,RowCount=1,Dock=DockStyle.Fill};
   buttons.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));buttons.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,50));
   buttons.Controls.Add(extract,0,0);buttons.Controls.Add(rueExtract,1,0);
   t.Controls.Add(buttons,0,7);t.SetColumnSpan(buttons,3);

   save.Click+=(s,e)=>{try{
    var rows=new List<string>();for(int i=0;i<Keys.Length;i++)rows.Add(Keys[i]+"="+fields[i].Text.Trim().Trim('"'));
    File.WriteAllLines(FileName,rows.ToArray(),new UTF8Encoding(false));f.DialogResult=DialogResult.OK;
   }catch(Exception ex){MessageBox.Show(f,ex.Message,"设置未保存");}};
   t.Controls.Add(save,2,8);f.Controls.Add(t);f.ShowDialog(parent);
  }
 }
}
