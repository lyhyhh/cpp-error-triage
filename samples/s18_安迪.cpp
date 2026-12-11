#include <iostream>
#include <string>
using namespace std;
int main(){
    int n;
    cin>>n;
    string s;
    for(int i=1;i<=n;i++){
        s += "*";
        cout<<s<<endl;
    }
    return 0;
}
