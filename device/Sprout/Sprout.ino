// Sprout Direct. ESP32-C3 / AI Passport. Application only. No automatic OTA.
#include <FoloToyAIPassport.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <Preferences.h>
#include <mbedtls/md.h>
#include <time.h>
#include "sprites.h"
using folotoy::Button;
folotoy::AIPassport badge;
auto &lcd=badge.display;
Preferences prefs;
WiFiClientSecure tls;
struct Settings {
 char hostname[96], ca[2048], ssid[2][33], pw[2][65];
 uint8_t secret[32];
 uint16_t port;
};
static Settings cfg={};
static uint16_t stripe[128*4];
static uint8_t captions[6][2688];
static int16_t samples[640];
static uint8_t volume=38,net=0,anim=0;
static uint32_t lastFrame=0,lastConnect=0,lastInput=0;
static bool configured=false,wasOnline=false,dimmed=false,audioOK=false,batteryOK=false;
const uint16_t amber=0xfd05,white=0xffff,muted=0x9cf3,dark=0x0841;
void label(const char *s,int y,int scale,uint16_t color){
 int w=strlen(s)*6*scale;
 lcd.setTextSize(scale);lcd.setTextColor(color,dark);
 lcd.setCursor(max(0,(240-w)/2),y);lcd.print(s);
}
void face(int expression,int frame){
 const uint32_t *bits=sprites[expression*16+frame%16];
 for(int y=0;y<32;y++){
  for(int x=0;x<128;x++)stripe[x]=(bits[y]&(1u<<(x/4)))?amber:dark;
  for(int j=1;j<4;j++)memcpy(stripe+j*128,stripe,256);
  lcd.drawRGBBitmap(56,38+y*4,stripe,128,4);
 }
}
void animate(int expression){
 if(millis()-lastFrame>135){
  lastFrame=millis();face(expression,anim++%16);
 }
}
void header(){
 lcd.fillRect(0,0,240,38,dark);
 lcd.setTextSize(1);lcd.setCursor(27,18);lcd.setTextColor(amber);lcd.print("SPROUT / GPT");
 lcd.setCursor(130,18);lcd.setTextColor(white);lcd.printf("VOL %02d",volume);
 if(batteryOK){int n=badge.battery.percent();if(n>=0){lcd.setCursor(188,18);lcd.printf("%d%%",n);}}
}
void stage(const char *title,const char *hint,int expression){
 header();face(expression,0);lcd.fillRect(0,167,240,153,dark);
 label(title,191,2,white);label(hint,231,1,muted);
 lcd.fillRoundRect(96,291,48,4,2,amber);
}
void idle(){
 stage("Ready","OK to talk    + / - volume",0);
 lastInput=millis();
}
void subpage(unsigned pg){
 for(int y=0;y<96;y+=2){
  for(int i=0;i<448;i++){
   int k=y*224+i;
   stripe[i]=captions[pg][k/8]&(128>>(k%8))?white:dark;
  }
  lcd.drawRGBBitmap(8,172+y,stripe,224,2);
 }
}
bool valid(const Settings &s){
 return !s.hostname[95]&&!s.ca[2047]&&!s.ssid[0][32]&&!s.ssid[1][32]&&!s.pw[0][64]&&!s.pw[1][64]&&s.hostname[0]&&s.ssid[0][0]&&s.port&&strstr(s.ca,"BEGIN CERTIFICATE")&&strstr(s.ca,"END CERTIFICATE");
}
bool pairUsb(){
 stage("USB pairing","Connect the private setup tool",11);
 uint32_t begin=millis();
 Serial.setTimeout(5000);
 while(millis()-begin<120000){
  if(Serial.available()){
   String l=Serial.readStringUntil('\n');l.trim();
   if(l!="SPROUT01")continue;
   static Settings next;
   memset(&next,0,sizeof(next));
   Serial.println("SPROUT READY");
   if(Serial.readBytes((uint8_t*)&next,sizeof(next))!=sizeof(next))continue;
   next.hostname[95]=next.ca[2047]=0;
   for(int i=0;i<2;i++){next.ssid[i][32]=0;next.pw[i][64]=0;}
   if(!valid(next))continue;
   if(prefs.putBytes("endpoint",&next,sizeof(next))==sizeof(next)){
    cfg=next;memset(&next,0,sizeof(next));Serial.println("SPROUT STORED");return true;
   }
  }
  delay(10);
 }
 return false;
}
static_assert(sizeof(Settings)==2374,"USB format mismatch");
void connectNet(){
 lastConnect=millis();
 WiFi.disconnect(false,false);
 WiFi.begin(cfg.ssid[net],cfg.pw[net]);
 stage("Connecting","2.4 GHz Wi-Fi",11);
}
bool sendBytes(const uint8_t *src,size_t len){
 uint32_t start=millis();
 while(len){
  if(!tls.connected()||millis()-start>4500)return false;
  size_t sent=tls.write(src,len);if(!sent)return false;
  src+=sent;len-=sent;
 }
 return true;
}
bool receive(uint8_t *dst,size_t len,uint32_t timeout,bool show=false){
 uint32_t start=millis();
 while(len){
  if(millis()-start>timeout)return false;
  if(tls.available()){
   int n=tls.read(dst,len);if(n<0)return false;
   dst+=n;len-=n;
  }else{
   if(!tls.connected())return false;
   if(show){badge.update();if(badge.buttons.wasPressed(Button::Ok))return false;animate(11);}
   delay(1);
  }
 }
 return true;
}
bool loginServer(){
 for(int i=0;i<100&&time(nullptr)<1700000000;i++){animate(11);delay(60);}
 if(time(nullptr)<1700000000)return false;
 tls.setCACert(cfg.ca);tls.setHandshakeTimeout(10);
 if(!tls.connect(cfg.hostname,cfg.port,8500))return false;
 uint8_t hello[36],mac[32],result;
 if(!receive(hello,36,5500)||memcmp(hello,"SP01",4))return false;
 const auto *sha=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
 if(!sha||mbedtls_md_hmac(sha,cfg.secret,32,hello+4,32,mac)!=0)return false;
 return sendBytes(mac,32)&&receive(&result,1,5500)&&result=='R';
}
bool speak(){
 if(!audioOK||!badge.audio.setVolume(0))return false;
 stage("Connecting","Opening private voice channel",11);
 if(!loginServer())return false;
 stage("Listening","Speak now    OK to send",21);
 for(int i=0;i<24;i++)if(badge.audio.read(samples,640,0)<640)break;
 unsigned lastVoice=0,voiced=0;
 const uint32_t start=millis();
 for(unsigned i=0;i<475;i++){
  badge.update();
  if(badge.buttons.wasPressed(Button::Ok)||millis()-start>19500)break;
  if(badge.audio.read(samples,640,200)!=640)return false;
  uint32_t level=0;
  for(int j=1;j<640;j++)level+=abs(int(samples[j])-int(samples[j-1]));
  if(level/639>65){lastVoice=i;voiced++;}
  const uint8_t n[2]={5,0};
  if(!sendBytes(n,2)||!sendBytes((const uint8_t*)samples,1280))return false;
  lcd.fillRect(40,260,160,4,dark);
  lcd.fillRect(40,260,min(uint32_t(160),level/800),4,amber);
  animate(21);
  if(voiced>=4&&i>lastVoice+33)break;
  if(!voiced&&i>210)break;
 }
 uint8_t end[2]={0,0};
 if(!sendBytes(end,2))return false;
 stage("Thinking","OK to cancel",11);
 uint8_t hdr[7];
 if(!receive(hdr,1,57000,true)||hdr[0]!='A'||!receive(hdr+1,6,5000))return false;
 int emotion=hdr[1],pages=hdr[2];
 uint32_t len=uint32_t(hdr[3])<<24|uint32_t(hdr[4])<<16|uint32_t(hdr[5])<<8|hdr[6];
 if(emotion>=21||pages<1||pages>6||len==0||len>1120000||len%2)return false;
 if(!receive(&captions[0][0],pages*2688,7000))return false;
 lcd.fillRect(0,167,240,153,dark);label("OK to stop",287,1,muted);face(emotion,0);
 if(!badge.audio.setVolume(volume))return false;
 int prev=-1;
 for(uint32_t pos=0;pos<len;){
  badge.update();if(badge.buttons.wasPressed(Button::Ok))break;
  int pg=int(pos*pages/len);if(prev!=pg){subpage(pg);prev=pg;}
  size_t n=min((uint32_t)sizeof(samples),len-pos);
  if(!receive((uint8_t*)samples,n,6000))return false;
  if(badge.audio.write(samples,n/2,300)!=n/2)return false;
  if(millis()-lastFrame>200){lastFrame=millis();face(emotion==0?22:emotion,anim++%16);}
  pos+=n;
 }
 delay(110);return true;
}
void setup(){
 Serial.begin(115200);
 folotoy::PassportConfig bc;bc.audio=true;bc.brightness=52;
 if(!badge.begin(bc)){Serial.println("board init failed");return;}
 lcd.setTextWrap(false);lcd.fillScreen(dark);
 batteryOK=badge.battery.begin(Wire);
 audioOK=badge.audio.setVolume(0)&&badge.audio.setMicrophoneGain(24);
 if(!audioOK){stage("Audio error","Check codec",4);return;}
 if(!prefs.begin("sprout1",false)){stage("Storage","Not available",4);audioOK=false;return;}
 bool have=prefs.getBytesLength("endpoint")==sizeof(cfg)&&prefs.getBytes("endpoint",&cfg,sizeof(cfg))==sizeof(cfg)&&valid(cfg);
 stage("Sprout","Hold UP for USB setup",0);
 for(int i=0;i<75;i++){badge.update();delay(15);}
 if(!have||badge.buttons.isPressed(Button::Up))have=pairUsb()||have;
 prefs.end();configured=have;
 if(!have){stage("Setup needed","Restart to pair via USB",11);return;}
 WiFi.persistent(false);WiFi.mode(WIFI_STA);WiFi.setAutoReconnect(true);
 configTime(0,0,"pool.ntp.org","time.cloudflare.com");connectNet();
}
void loop(){
 if(!configured||!audioOK){delay(100);return;}
 badge.update();bool online=WiFi.status()==WL_CONNECTED;
 if(!online){
  if(wasOnline||millis()-lastConnect>18000){
   if(cfg.ssid[1][0])net^=1;
   connectNet();
  }
  wasOnline=false;animate(11);delay(15);return;
 }
 if(!wasOnline){wasOnline=true;dimmed=false;lcd.setBrightness(52);idle();}
 auto &key=badge.buttons;
 if(key.wasPressed(Button::Up)||key.wasPressed(Button::Down)||key.wasPressed(Button::Ok)){
  lastInput=millis();
  if(dimmed){lcd.setBrightness(52);dimmed=false;idle();return;}
  if(key.wasPressed(Button::Ok)){
   bool ok=speak();tls.stop();badge.audio.setVolume(0);
   if(!ok){stage("Try again","Check network or voice server",4);delay(1900);}
   idle();
  }else{volume=constrain((int)volume+(key.wasPressed(Button::Up)?5:-5),0,85);header();}
 }
 if(!dimmed&&millis()-lastInput>75000){lcd.setBrightness(8);dimmed=true;}
 if(!dimmed)animate(0);
 delay(12);
}
