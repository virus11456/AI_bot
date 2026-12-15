"""USB setup for a device already running Sprout. No flash operations."""
import getpass,struct,sys,time,argparse
from pathlib import Path
def payload(root,nets,port):
    ca=(root/'ca.pem').read_bytes()
    host=(root/'host').read_bytes().strip()
    token=bytes.fromhex((root/'device.hex').read_text().strip())
    if not 1<=len(host)<=95 or not 1<=port<=65535 or len(token)!=32 or len(ca)>2047 or b'BEGIN CERTIFICATE' not in ca or b'END CERTIFICATE' not in ca:raise ValueError('Invalid keys or endpoint')
    ssid,password=zip(*[(s.encode(),p.encode()) for s,p in nets])
    if len(nets)!=2 or not ssid[0] or any(len(s)>32 or b'\x00' in s or b'\x00' in p or (s and not 8<=len(p)<=63) or (not s and p) for s,p in zip(ssid,password)):raise ValueError('Check SSID / WPA password lengths')
    return struct.pack('<96s2048s33s33s65s65s32sH',host,ca,*ssid,*password,token,port)
def send(dev,data):
    def wait(expected):
        limit=time.monotonic()+6
        while time.monotonic()<limit:
            if dev.readline().strip()==expected:return
        raise TimeoutError('Sprout setup did not confirm')
    dev.reset_input_buffer()
    dev.write(b'SPROUT01\n')
    wait(b'SPROUT READY')
    if dev.write(data)!=2374:raise IOError('partial write')
    wait(b'SPROUT STORED')
if __name__=='__main__':
    import serial
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path);p.add_argument('device');p.add_argument('--port',type=int,default=9443)
    args=p.parse_args()
    if not sys.stdin.isatty() or not args.device.startswith(('/dev/cu.usb','/dev/ttyACM','/dev/ttyUSB')):sys.exit('Use an interactive local USB serial device')
    nets=[]
    for i in (1,2):
        ssid=input(f'2.4 GHz Wi-Fi {i} SSID'+(' (optional)' if i==2 else '')+' > ')
        nets.append((ssid,getpass.getpass('Wi-Fi password > ') if ssid else ''))
    data=payload(args.folder,nets,args.port)
    if input('Confirm Sprout USB pairing screen on this device. Type PAIR > ')!='PAIR':sys.exit('Cancelled')
    with serial.Serial(args.device,115200,timeout=.4,write_timeout=4,exclusive=True) as dev:
        time.sleep(1.6);send(dev,data)
    print('Setup confirmed')
